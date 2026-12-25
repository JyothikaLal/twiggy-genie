"""Opt-in provider diagnostic: one small synthetic tool-calling request.
Does not send a user's profile, token, cart or conversation, or print secrets.
"""
import os
from app.agent.llm import complete,tool_definitions
from app.config import GROQ_MODEL

def main():
    model=os.getenv("GROQ_MODEL",GROQ_MODEL)
    print("Configured model:", model)
    if not os.getenv("GROQ_API_KEY","").strip():
        print("No Groq API key configured. Set it in .env.")
        return 1
    try:
        reply=complete([
            {"role":"system","content":"Call the view_cart tool with an empty JSON argument object. Do not invent tool names."},
            {"role":"user","content":"Show my cart."}
        ],tool_definitions())
    except Exception as exc:
        print("Provider request failed:", type(exc).__name__)
        status=getattr(exc,"status_code",None)
        if status is not None: print("HTTP status:",status)
        body=getattr(exc,"body",None)
        if isinstance(body,dict):
            inner=body.get("error",body)
            code=inner.get("code") if isinstance(inner,dict) else None
            if isinstance(code,str) and code.replace("_","").replace("-","").isalnum() and len(code)<=80:
                print("Provider error code:",code)
        print("Check key, account quota, network and model availability in Groq Console.")
        # Intentionally do not print exception body, headers or credential values.
        return 1
    print("Provider responded. Tool calls:",len(reply.calls))
    print("Prompt/completion tokens:",reply.prompt_tokens,reply.completion_tokens)
    if not any(c.get("function",{}).get("name")=="view_cart" for c in reply.calls):
        print("The provider responded but did not follow the tool-call request.")
        return 2
    print("Groq tool-calling diagnostic passed.")
    return 0

if __name__=="__main__":
    raise SystemExit(main())
