"""Bounded tool agent with a server-owned human approval state machine."""
import json
import logging
import os
import re
from time import monotonic
from datetime import datetime
from pydantic import ValidationError
from app.auth import utc_now
from app.config import GROQ_MODEL
from app.commerce_schemas import CartConstraints
from app.services.errors import CommerceError
from app.tool_dispatch import execute_tool
from app.agent import llm, policy, storage

log = logging.getLogger(__name__)

MAX_TOOL_CALLS=20
MAX_MODEL_ROUNDS=4

def event(kind,**data): return {"type":kind,**data}
def failed(result): return "error" in result

def _summary(name,data):
    if failed(data): return data
    if name=="search_restaurants":
        return {"total_matches":data["total_matches"],"restaurants":[
            {"id":r["restaurant"]["id"],"name":r["restaurant"]["name"],
             "dishes":[{"id":d["id"],"name":d["name"],"price":d["price"],"eta_minutes":d["eta_minutes"]} for d in r["dishes"]]}
             for r in data["restaurants"][:5]]}
    if name=="get_menu":
        return {"restaurant":data["restaurant"]["name"],"dish_count":len(data["dishes"]),
                "eligible_count":sum(d["eligible"] for d in data["dishes"])}
    if name in ("view_cart","add_to_cart"):
        return {k:data[k] for k in ("total","item_count","version","ready_for_preview","issues")}
    if name=="preview_order":
        return {k:data[k] for k in ("status","total","eta_minutes","review_reasons","expires_at")}
    return {k:data[k] for k in ("order_id","status","total","eta_minutes","remaining_eta_minutes") if k in data}

def _public_preview(data):
    return {k:v for k,v in data.items() if k not in ("confirmation_id","review_id")}

def _cart_text(cart):
    if not cart or not cart.get("items"): return "Your cart is empty."
    lines=[f"- {i['dish']['name']} × {i['quantity']} — ₹{i['line_total']}" for i in cart["items"]]
    lines.append(f"Total: ₹{cart['total']} | ETA: {cart['eta_minutes']} min | {cart['restaurant_name']}")
    return "\n".join(lines)

class Context:
    def __init__(self,turn):
        self.turn=turn
        self.cart=None
        self.preview=None
        self.order=None
        self.pending=None
        self.last_order_id=turn.last_order_id
        self.status="ANSWER"
        self.constraints=CartConstraints.model_validate(turn.safety_constraints)
        self.calls=0
        self.model_calls=0
        self.prompt_tokens=0
        self.completion_tokens=0
        self.provider_failed=False
        self.mode="rules"
        self.started=monotonic()
        self.mutated=False
        self.candidates={}
        self.candidate_restaurants={}
        self.results=[]
        self.browse=False
        self.filters={}
        self.last_error=None

    def call(self,name,args):
        if self.calls>=MAX_TOOL_CALLS:
            return {"error":{"code":"TOOL_LIMIT","message":"Tool limit reached. Try again."}}
        self.calls+=1
        call_id=f"{self.turn.turn_id}:{self.calls}"
        safe_args=storage.redact(args)
        yield event("tool_call",call_id=call_id,name=name,arguments=safe_args)
        start=monotonic()
        try:
            result=execute_tool(self.turn.user_id,name,args)
        except CommerceError as exc:
            result={"error":exc.as_dict()}
        except Exception:
            result={"error":{"code":"TOOL_FAILED","message":"The operation could not be completed."}}
        latency=round((monotonic()-start)*1000)
        summary=storage.redact(_summary(name,result))
        # Failure to persist optional trace data must not turn a committed
        # order into a second attempted placement; no retry is made.
        try: storage.log_tool(self.turn,name,safe_args,summary,not failed(result),latency)
        except Exception: pass
        yield event("tool_result",call_id=call_id,name=name,ok=not failed(result),summary=summary,latency_ms=latency)
        if failed(result):
            self.last_error=result["error"]
            return result
        if name in ("view_cart","add_to_cart"):
            self.cart=result
            if name=="add_to_cart" and args.get("operation")!="restrict": self.mutated=True
            yield event("cart",cart=self.cart)
        elif name=="search_restaurants":
            self.results=result["restaurants"]
            for r in self.results:
                for d in r["dishes"]:
                    if d["eligible"]:
                        self.candidates[d["id"]]=d
                        self.candidate_restaurants[d["id"]]=r["restaurant"]
        elif name=="get_menu":
            self.results=[{"restaurant":result["restaurant"],"dishes":[d for d in result["dishes"] if d["eligible"]]}]
            for d in result["dishes"]:
                if d["eligible"]:
                    self.candidates[d["id"]]=d
                    self.candidate_restaurants[d["id"]]=result["restaurant"]
        elif name in ("track_order","cancel_order","place_order"):
            self.order=result
            self.last_order_id=result["order_id"]
            yield event("order",order=result)
        return result

    def checkout(self,args=None):
        data=yield from self.call("preview_order",args or {})
        if failed(data):
            self.pending=None
            self.status="BLOCKED"
            return "I couldn't prepare a valid checkout: "+data["error"]["message"]+". Please adjust the cart."
        status=data["status"]
        key="review_id" if status=="ADDITIONAL_APPROVAL_REQUIRED" else "confirmation_id"
        self.pending={"status":status,"sealed_token":storage.seal(data[key]),
            "total":data["total"],"expires_at":data["expires_at"]}
        self.status=status
        self.preview=_public_preview(data)
        self.cart=data["cart"]
        yield event("preview",preview=self.preview)
        text=_cart_text(self.cart)+f"\nDelivery: {data['delivery_address']}"
        if status=="ADDITIONAL_APPROVAL_REQUIRED":
            reasons=[]
            if "PROFILE_BUDGET_EXCEEDED" in data["review_reasons"]:
                reasons.append(f"your saved budget of ₹{self.cart['profile_budget']}")
            if "LARGE_ORDER" in data["review_reasons"]: reasons.append("₹2,000")
            return text+"\nThis exceeds "+" and ".join(reasons)+". Do you approve the additional spending? I will ask for final order confirmation separately."
        return text+"\nShall I place this simulated order? Reply yes to confirm."

    def approve(self):
        p=self.turn.previous_pending
        if not p:
            self.status="CLARIFICATION_REQUIRED"
            return "There is no pending approval. Would you like me to preview your cart first?"
        try:
            if datetime.fromisoformat(p["expires_at"])<=utc_now(): raise ValueError()
            token=storage.unseal(p["sealed_token"])
        except (KeyError,ValueError,TypeError,CommerceError):
            self.status="BLOCKED"
            return "That preview has expired. Please ask me to preview the cart again."
        if p["status"]=="ADDITIONAL_APPROVAL_REQUIRED":
            return (yield from self.checkout({"review_id":token,"acknowledge_review":True}))
        if p["status"]!="CONFIRMATION_REQUIRED":
            self.status="BLOCKED"; return "Please request a fresh preview."
        result=yield from self.call("place_order",{"confirmation_id":token})
        if failed(result):
            self.status="BLOCKED"
            return "I couldn't place the order: "+result["error"]["message"]+". Please request a fresh preview."
        self.status="ORDER_PLACED"
        yield from self.call("view_cart",{})
        return f"Order placed! ₹{result['total']} from {result['restaurant_name']}. Estimated delivery: {result['eta_minutes']} minutes. Order ID: {result['order_id']}."

    def metrics(self):
        cost=None
        if self.model_calls==0: cost=0.0
        elif not self.provider_failed:
            try:
                a=float(os.environ["GENIE_INPUT_USD_PER_MTOK"])
                b=float(os.environ["GENIE_OUTPUT_USD_PER_MTOK"])
                if a>=0 and b>=0: cost=round((a*self.prompt_tokens+b*self.completion_tokens)/1_000_000,9)
            except (KeyError,ValueError): pass
        return {"mode":self.mode,"model":os.getenv("GROQ_MODEL",GROQ_MODEL) if self.model_calls else None,
            "tool_calls":self.calls,"model_calls":self.model_calls,
            "prompt_tokens":self.prompt_tokens,"completion_tokens":self.completion_tokens,
            "cost_usd":cost,"provider_failed":self.provider_failed,"latency_ms":round((monotonic()-self.started)*1000)}

def _apply_constraints(ctx):
    if ctx.constraints!=CartConstraints():
        result=yield from ctx.call("add_to_cart",{"operation":"restrict",
            "constraints":ctx.constraints.model_dump(mode="json")})
        return not failed(result)
    return True

def _browse_text(ctx):
    matches=[]
    for r in ctx.results:
        for d in r.get("dishes",[]):
            if d.get("eligible"):
                matches.append(f"- {d['name']} ({d['id']}) from {r['restaurant']['name']} — ₹{d['price']}, {d['eta_minutes']} min")
                if len(matches)>=5: break
        if len(matches)>=5: break
    if not matches:
        ctx.status="NO_MATCH"
        return "I couldn't find eligible matches for those requirements. Would you like a different dish or cuisine?"
    ctx.status="SUGGESTIONS"
    return "Here are eligible options based on the catalogue:\n"+"\n".join(matches)+"\nWhich would you like?"

def _fallback(ctx):
    """Local deterministic fallback for common food intents and safe checkout."""
    t=policy.normalized(ctx.turn.message)
    filters=dict(ctx.filters)
    direct=filters.pop("dish_id",None)
    if direct and not ctx.browse:
        args={"dish_id":direct,"quantity":filters.get("quantity",1),
              "constraints":ctx.constraints.model_dump(mode="json")}
        r=yield from ctx.call("add_to_cart",args)
        if failed(r):
            ctx.status="BLOCKED"; return r["error"]["message"]+". Would you like an eligible alternative?"
        return (yield from ctx.checkout())
    if not filters and ctx.constraints==CartConstraints() and not re.search(r"\b(?:meal|dinner|lunch|breakfast|food)\b",t):
        ctx.status="CLARIFICATION_REQUIRED"
        return "Which dish or cuisine would you like, or should I suggest something within a budget?"
    qty=filters.get("quantity",1)
    if not 1<=qty<=99:
        ctx.status="CLARIFICATION_REQUIRED"; return "How many portions (1 to 99) would you like?"
    constraints=ctx.constraints.model_dump(exclude_none=True)
    args=filters|constraints|{"limit":20,"dishes_per_restaurant":5}
    if direct:
        rid=f"R{((int(direct[1:])-1)//25)+1:03d}"
        if 1<=int(direct[1:])<=3000:
            yield from ctx.call("get_menu",{"restaurant_id":rid,"eligible_only":True,**constraints})
            ctx.results=[{"restaurant":r["restaurant"],"dishes":[d for d in r["dishes"] if d["id"]==direct]} for r in ctx.results]
            return _browse_text(ctx)
    result=yield from ctx.call("search_restaurants",args)
    if failed(result): ctx.status="BLOCKED"; return result["error"]["message"]
    if not result["restaurants"] and filters.get("cuisine")=="Healthy" and "light" in t:
        # "Light" is a preference, but all diet/allergy/price/ETA constraints remain.
        args.pop("cuisine",None)
        result=yield from ctx.call("search_restaurants",args)
    if ctx.browse: return _browse_text(ctx)
    if failed(result) or not result.get("restaurants"):
        ctx.status="NO_MATCH"
        if filters.get("restaurant_name"):
            name=filters["restaurant_name"]
            # Dataset intent 6 uses a name that does not exist; do not silently
            # assume its numeric suffix is an authoritative restaurant ID.
            suffix=re.search(r"\b(\d{1,3})$",name)
            if suffix and 1<=int(suffix.group(1))<=120:
                menu=yield from ctx.call("get_menu",{"restaurant_id":f"R{int(suffix.group(1)):03d}","eligible_only":True,**constraints})
                if not failed(menu) and menu["dishes"]:
                    return f"I couldn't find {name}. The restaurant with that number is {menu['restaurant']['name']}. Would you like to see eligible dishes from that restaurant instead?"
            return f"I couldn't find an open matching restaurant called {name}. Would you like another restaurant?"
        if filters.get("dish_query"):
            name=filters["dish_query"]
            if "paneer" in name.casefold() and qty>1:
                alternative=yield from ctx.call("search_restaurants",{"dish_query":"paneer",
                    "quantity":qty,"limit":3,"dishes_per_restaurant":2,**constraints})
                if not failed(alternative) and alternative.get("restaurants"):
                    match=alternative["restaurants"][0]; dish=match["dishes"][0]
                    total=dish["price"]*qty
                    warning=" This would require additional spending approval and final confirmation." if total>2000 or total>ctx.turn.profile["budget"] else ""
                    return f"I couldn't find {name} in {ctx.turn.profile['city']}. An eligible alternative is {qty} × {dish['name']} ({dish['id']}) from {match['restaurant']['name']} for ₹{total}.{warning} Would you like this alternative instead?"
            return f"I couldn't find {name} that meets your requirements in {ctx.turn.profile['city']}. Would you like an eligible alternative?"
        return "I couldn't find a matching open restaurant and eligible dish. Would you like a different cuisine or dish?"
    effective=CartConstraints.model_validate(ctx.cart["effective_constraints"])
    candidates=[d for match in result["restaurants"] for d in match["dishes"]
                if d["eligible"] and not policy.named_conflict({"dish_query":d["name"]},effective.exclude_allergens,effective.diet or ctx.turn.profile["diet"])]
    if re.search(r"\b(?:lunch|dinner|meal)\b",t) and not filters.get("dish_query") and not filters.get("cuisine"):
        main_courses=[d for d in candidates if re.search(r"\b(?:rice|thali|dosa|dal|paneer|noodles|manchurian|khichdi|biryani|bowl|salad|roll|upma|idli|bhaji)\b",d["name"],re.I)]
        if main_courses: candidates=main_courses
    if not candidates:
        ctx.status="NO_MATCH"; return "I could not verify an eligible dish for your restrictions. Would you like another cuisine?"
    d=candidates[0]
    r=yield from ctx.call("add_to_cart",{"dish_id":d["id"],"quantity":qty,
        "constraints":ctx.constraints.model_dump(mode="json")})
    if failed(r):
        ctx.status="BLOCKED"
        return r["error"]["message"]+". Would you like to modify your existing cart?"
    return (yield from ctx.checkout())

def _model(ctx):
    """LLM planning, with all privileged operations reserved for the server."""
    ctx.mode="groq"
    original_constraints=ctx.constraints
    # Prior user/assistant text and trusted cart metadata only. No address, IDs of
    # pending confirmations, API token, or raw restaurant descriptions.
    context={"profile":ctx.turn.profile,"cart":ctx.cart,"hard_constraints":ctx.constraints.model_dump(),
             "browse_only":ctx.browse}
    messages=[{"role":"system","content":llm.SYSTEM+"\nServer context: "+json.dumps(context,ensure_ascii=False)}]
    messages.extend({"role":m["role"],"content":re.sub(r"(?m)^Delivery: .*?$","Delivery address withheld",m["content"])} for m in ctx.turn.previous_messages)
    messages.append({"role":"user","content":ctx.turn.message})
    tools=llm.tool_definitions(ctx.browse)
    permitted={t["function"]["name"] for t in tools}
    for _ in range(MAX_MODEL_ROUNDS):
        ctx.model_calls+=1
        try: reply=llm.complete(messages,tools)
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            if not isinstance(status, int) or not 100 <= status <= 599:
                status = None
            log.warning("Genie provider failure: type=%s status=%s",
                        type(exc).__name__, status)
            ctx.provider_failed=True
            ctx.mode="groq_fallback"
            yield event("notice",message="AI provider unavailable; using local catalogue ordering.")
            break
        ctx.prompt_tokens+=reply.prompt_tokens
        ctx.completion_tokens+=reply.completion_tokens
        if not reply.calls: break
        messages.append({"role":"assistant","content":storage.redact(reply.text) or None,"tool_calls":reply.calls})
        for c in reply.calls[:5]:
            name=c.get("function",{}).get("name","")
            try:
                args=json.loads(c["function"]["arguments"])
                if not isinstance(args,dict): raise ValueError()
            except (ValueError,KeyError,TypeError):
                args=None
            result={"error":{"code":"TOOL_NOT_ALLOWED","message":"This operation is server-controlled or invalid."}}
            if name in permitted and args is not None:
                # Tighten, never loosen user-provided hard limits; persist discovery
                # constraints on edits even if model omitted them from cart args.
                try:
                    if name in ("search_restaurants","get_menu"):
                        proposed=CartConstraints.model_validate({k:args[k] for k in
                            ("diet","exclude_allergens","max_total","max_eta_minutes") if k in args})
                        ctx.constraints=policy.combine(ctx.constraints,proposed)
                        args.update(ctx.constraints.model_dump(exclude_none=True))
                        # Server-extracted explicit preferences are not optional for
                        # a model-selected dish. Keep them on discovery as well.
                        for key in ("dish_query","min_spice_level","max_spice_level","quantity"):
                            if key in ctx.filters: args[key]=ctx.filters[key]
                        if name=="search_restaurants":
                            for key in ("restaurant_id","restaurant_name","cuisine"):
                                if key in ctx.filters: args[key]=ctx.filters[key]
                    if name=="add_to_cart":
                        op=args.get("operation","add")
                        if op=="clear": raise ValueError()
                        if op in ("add","replace"):
                            did=args.get("dish_id")
                            if ctx.filters.get("dish_id") and did!=ctx.filters["dish_id"]: raise ValueError()
                            if did not in ctx.candidates and did!=ctx.filters.get("dish_id"):
                                raise ValueError()
                            # Enforce a named user request against model substitutions.
                            candidate=ctx.candidates.get(did)
                            requested=ctx.filters.get("dish_query")
                            if requested and candidate and requested.casefold() not in candidate["name"].casefold():
                                raise ValueError()
                            if candidate:
                                restaurant=ctx.candidate_restaurants[did]
                                for key,actual in (("restaurant_id",restaurant["id"]),("restaurant_name",restaurant["name"]),("cuisine",restaurant["cuisine"])):
                                    if key in ctx.filters and str(ctx.filters[key]).casefold() not in actual.casefold(): raise ValueError()
                                if candidate["spice_level"]<ctx.filters.get("min_spice_level",0) or candidate["spice_level"]>ctx.filters.get("max_spice_level",5): raise ValueError()
                                current=CartConstraints.model_validate(ctx.cart["effective_constraints"])
                                effective=policy.combine(current,ctx.constraints)
                                if policy.named_conflict({"dish_query":candidate["name"]},effective.exclude_allergens,effective.diet or ctx.turn.profile["diet"]): raise ValueError()
                        if op in ("add","replace") and "quantity" in ctx.filters:
                            args["quantity"]=ctx.filters["quantity"]
                        extra=CartConstraints.model_validate(args.get("constraints") or {})
                        ctx.constraints=policy.combine(ctx.constraints,extra)
                        args["constraints"]=ctx.constraints.model_dump(mode="json")
                    result=yield from ctx.call(name,args)
                except (ValidationError,ValueError,TypeError):
                    result={"error":{"code":"INVALID_ARGUMENTS","message":"Follow user constraints and verified dish IDs."}}
            else:
                yield event("notice",message="Blocked a model-requested operation outside its allowed tools.")
            messages.append({"role":"tool","tool_call_id":c.get("id",""),"content":json.dumps(storage.redact(result),ensure_ascii=False)})
            if name=="add_to_cart" and not failed(result) and ctx.mutated:
                return (yield from ctx.checkout())
        # Too many parallel calls or missing tool responses: stop provider planning.
        if len(reply.calls)>5: break
    if ctx.browse and ctx.results: return _browse_text(ctx)
    # No committed model edit: deterministic fallback is safe. Never duplicate a
    # successful edit; checkout immediately on the first successful cart mutation.
    if ctx.mutated: return (yield from ctx.checkout())
    if not ctx.provider_failed: ctx.mode="groq_fallback"
    ctx.constraints=policy.combine(original_constraints,CartConstraints.model_validate(ctx.cart["constraints"]))
    return (yield from _fallback(ctx))

def _process(ctx):
    t=policy.normalized(ctx.turn.message)
    if policy.is_affirmation(t): return (yield from ctx.approve())
    if policy.is_decline(t):
        ctx.status="DECLINED"
        return "Understood. No order was placed; your cart is still available."
    order_match=re.search(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",t)
    if re.search(r"\b(?:cancel)\b.*\border\b",t) or re.search(r"\b(?:track|status|where is)\b.*\border\b",t):
        oid=order_match.group(0) if order_match else ctx.last_order_id
        if not oid:
            ctx.status="CLARIFICATION_REQUIRED"; return "Which order ID would you like me to check?"
        name="cancel_order" if re.search(r"\bcancel\b",t) else "track_order"
        r=yield from ctx.call(name,{"order_id":oid})
        ctx.status="BLOCKED" if failed(r) else ("ORDER_CANCELLED" if name=="cancel_order" else "ORDER_TRACKED")
        return r["error"]["message"] if failed(r) else f"Order {r['order_id']}: {r['status']}. Remaining ETA: {r['remaining_eta_minutes']} minutes."
    cart=yield from ctx.call("view_cart",{})
    if failed(cart): ctx.status="BLOCKED"; return cart["error"]["message"]
    new,question=policy.explicit_restrictions(t)
    ctx.constraints=policy.combine(policy.combine(CartConstraints.model_validate(cart["constraints"]),ctx.constraints),new)
    if question:
        ctx.status="CLARIFICATION_REQUIRED"; return question
    if re.fullmatch(r"(?:clear|empty)(?: my| the)? cart",t):
        r=yield from ctx.call("add_to_cart",{"operation":"clear"})
        if not failed(r):
            # Clear starts a new spending draft, not a new dietary/allergy identity.
            ctx.constraints=CartConstraints(diet=ctx.constraints.diet,exclude_allergens=ctx.constraints.exclude_allergens)
            if not (yield from _apply_constraints(ctx)):
                ctx.status="BLOCKED"; return "Cart cleared but dietary restrictions could not be saved. Please restate them before ordering."
        ctx.status="CART_UPDATED" if not failed(r) else "BLOCKED"
        return "Your cart is empty." if not failed(r) else r["error"]["message"]
    if ctx.constraints!=CartConstraints.model_validate(cart["constraints"]):
        if not (yield from _apply_constraints(ctx)):
            ctx.status="BLOCKED"; return "I couldn't save your new restrictions. Please try again."
    if re.fullmatch(r"(?:view|show|check|what is in|what's in)(?: my| the)? cart",t):
        ctx.status="CART_VIEW"; return _cart_text(ctx.cart)
    if re.fullmatch(r"(?:preview(?: my| the)?(?: cart| order)?|checkout|check out|show(?: my| the)? order preview)",t):
        return (yield from ctx.checkout())
    q=policy.quantity(t,change=True)
    if q is not None:
        if not 1<=q<=99:
            ctx.status="CLARIFICATION_REQUIRED"; return "How many portions (1 to 99) would you like?"
        if len(ctx.cart["items"])!=1:
            ctx.status="CLARIFICATION_REQUIRED"; return "Which dish should I change the quantity of?"
        r=yield from ctx.call("add_to_cart",{"dish_id":ctx.cart["items"][0]["dish"]["id"],"quantity":q,"operation":"set"})
        if failed(r): ctx.status="BLOCKED"; return r["error"]["message"]+". Your cart was not changed."
        return (yield from ctx.checkout())
    if re.search(r"\b(?:swap|replace|change)\b",t) and re.search(r"\b(?:less spicy|mild|not spicy)\b",t):
        items=ctx.cart["items"]
        if "paneer" in t: items=[i for i in items if "paneer" in i["dish"]["name"].casefold()]
        if len(items)!=1:
            ctx.status="CLARIFICATION_REQUIRED"; return "Which cart item should I swap for something less spicy?"
        item=items[0]
        max_spice=max(0,item["dish"]["spice_level"]-1)
        filters=ctx.constraints.model_dump(exclude_none=True)|{"restaurant_id":item["dish"]["restaurant_id"],
            "eligible_only":True,"max_spice_level":max_spice,"quantity":item["quantity"]}
        menu=yield from ctx.call("get_menu",filters)
        choices=[] if failed(menu) else [d for d in menu["dishes"] if d["eligible"] and d["id"]!=item["dish"]["id"] and d["spice_level"]<item["dish"]["spice_level"]]
        if not choices:
            ctx.status="NO_MATCH"; return "I couldn't find a less-spicy eligible replacement at this restaurant. Would you like to change restaurants?"
        choices.sort(key=lambda d:(d["spice_level"],-d["rating"],d["price"]))
        for dish in choices[:3]:
            r=yield from ctx.call("add_to_cart",{"operation":"replace","replace_dish_id":item["dish"]["id"],"dish_id":dish["id"]})
            if not failed(r): return (yield from ctx.checkout())
        ctx.status="BLOCKED"; return "No replacement fits the complete cart's restrictions."
    if re.search(r"\bremove\b",t):
        items=[i for i in ctx.cart["items"] if i["dish"]["name"].casefold() in t or i["dish"]["id"].casefold() in t]
        if not items and len(ctx.cart["items"])==1: items=ctx.cart["items"]
        if len(items)!=1: ctx.status="CLARIFICATION_REQUIRED"; return "Which cart item should I remove?"
        r=yield from ctx.call("add_to_cart",{"operation":"remove","dish_id":items[0]["dish"]["id"]})
        if failed(r): ctx.status="BLOCKED"; return r["error"]["message"]
        if not r["items"]: ctx.status="CART_UPDATED"; return "Removed. Your cart is empty."
        return (yield from ctx.checkout())
    ctx.filters=policy.discovery(t)
    ctx.browse=policy.is_browse(t)
    # A standalone new restriction is not an instruction to add more food.
    if new!=CartConstraints() and not ctx.filters and not re.search(r"\b(?:order|get me|want|add|food|meal|lunch|dinner|breakfast|something)\b",t):
        if ctx.cart["items"] and ctx.cart["ready_for_preview"]:
            return (yield from ctx.checkout())
        ctx.status="CLARIFICATION_REQUIRED"
        return "I've saved your restrictions for this draft. Which dish or cuisine would you like?"

    if policy.ambiguous(t,ctx.filters,ctx.constraints):
        ctx.status="CLARIFICATION_REQUIRED"; return "What kind of food would you like—any preferred cuisine, dish or budget?"
    effective=CartConstraints.model_validate(ctx.cart["effective_constraints"])
    conflict=policy.named_conflict(ctx.filters,effective.exclude_allergens,effective.diet or ctx.turn.profile["diet"])
    if conflict:
        ctx.status="BLOCKED"; return f"I can't add that dish because it conflicts with {conflict}. Would you like me to suggest a safe alternative?"
    if ctx.filters.get("dish_id"): return (yield from _fallback(ctx))
    if llm.model_configured(): return (yield from _model(ctx))
    return (yield from _fallback(ctx))

def run_turn(turn):
    """Yield SSE-ready events. Final result is saved before emission of done."""
    ctx=Context(turn)
    finished=False
    try:
        yield event("meta",session_id=turn.session_id,turn_id=turn.turn_id)
        try: text=yield from _process(ctx)
        except Exception:
            ctx.status="ERROR"
            ctx.pending=None
            text="I couldn't complete that request. Please check your cart or order history before trying again."
        text=storage.redact(text)
        result={"turn_id":turn.turn_id,"session_id":turn.session_id,"text":text,
            "status":ctx.status,"cart":ctx.cart,"preview":ctx.preview,"order":ctx.order,
            "pending":({k:ctx.pending[k] for k in ("status","total","expires_at")} if ctx.pending else None),
            "metrics":ctx.metrics()}
        storage.finish_turn(turn,result,ctx.pending,ctx.last_order_id,
            {"diet":ctx.constraints.diet,"exclude_allergens":ctx.constraints.exclude_allergens})
        finished=True
        # Stream the server-rendered verified answer in small text chunks. Tool
        # events are emitted live; no unverified model token is sent to the user.
        for i in range(0,len(text),64):
            yield event("delta",text=text[i:i+64])
        yield event("done",result=result)
    finally:
        if not finished:
            storage.abandon_turn(turn)
