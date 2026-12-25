"""Verify Genie through the live HTTP SSE endpoint. No real purchase is made."""
import argparse
import json
import httpx

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url",default="http://127.0.0.1:8000")
    parser.add_argument("--place-test-order",action="store_true",
        help="Explicitly approve one simulated evaluation order")
    args=parser.parse_args()
    url=args.base_url.rstrip("/")
    with httpx.Client(timeout=httpx.Timeout(120,connect=10)) as client:
        def account(budget=500):
            r=client.post(url+"/api/eval/token",json={"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":budget})
            r.raise_for_status()
            headers={"Authorization":"Bearer "+r.json()["token"]}
            r=client.post(url+"/api/chat/sessions",headers=headers)
            r.raise_for_status()
            return headers,r.json()["session_id"]
        def say(headers,sid,text):
            print("\nUser:",text)
            final=None
            with client.stream("POST",url+f"/api/chat/sessions/{sid}/stream",
                headers=headers,json={"message":text}) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line.startswith("data: "): continue
                    event=json.loads(line[6:])
                    if event["type"]=="tool_call": print("  Tool:",event["name"])
                    elif event["type"]=="tool_result": print("  Result:", "ok" if event["ok"] else "blocked")
                    elif event["type"]=="notice": print("  Notice:",event["message"])
                    elif event["type"]=="done": final=event["result"]
                    elif event["type"]=="error": raise RuntimeError(event["message"])
            assert final is not None,"Stream ended without done"
            print("Genie:",final["text"])
            print("Status:",final["status"],"| Mode:",final["metrics"]["mode"],
                  "| Tools:",final["metrics"]["tool_calls"],"| LLM calls:",final["metrics"]["model_calls"])
            return final
        h,sid=account()
        p=say(h,sid,"order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian")
        assert p["status"]=="CONFIRMATION_REQUIRED" and 0<p["cart"]["total"]<=300 and p["cart"]["eta_minutes"]<=30,p
        assert all(i["dish"]["veg_type"]=="veg" and "peanut" not in i["dish"]["allergens"] and i["dish"]["spice_level"]>=3 for i in p["cart"]["items"])
        before=client.get(url+"/api/orders",headers=h).json()["orders"]
        assert not before,"Order existed before human confirmation"
        if args.place_test_order:
            order=say(h,sid,"yes")
            assert order["status"]=="ORDER_PLACED" and order["order"]["total"]==p["cart"]["total"]
            assert not order["cart"]["items"]
            again=say(h,sid,"yes")
            assert again["status"]!="ORDER_PLACED"
        else:
            print("No order placed. Use --place-test-order to approve the simulated order.")
        h2,sid2=account(5000)
        normal=say(h2,sid2,"order D2114")
        assert normal["status"]=="CONFIRMATION_REQUIRED" and normal["cart"]["total"]==272
        changed=say(h2,sid2,"make it two")
        assert changed["status"]=="CONFIRMATION_REQUIRED" and changed["cart"]["total"]==544
        spending=say(h2,sid2,"make it eight")
        assert spending["status"]=="ADDITIONAL_APPROVAL_REQUIRED" and spending["cart"]["total"]==2176
        # No spending approval sent on this separate draft. Tests verify both approval stages.
        assert not client.get(url+"/api/orders",headers=h2).json()["orders"]
        print("\nGenie smoke verification passed.")

if __name__=="__main__": main()
