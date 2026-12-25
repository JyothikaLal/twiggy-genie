"""Exercise the official MCP ClientSession against an actual HTTP server.

Run with --place-test-order to explicitly approve one simulated evaluation order.
No real purchases take place. A fresh eval account is created for each run.
"""
import argparse
import asyncio
import json
from importlib.metadata import version
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

EXPECTED_TOOLS = {"search_restaurants","get_menu","add_to_cart","view_cart",
                  "preview_order","place_order","track_order","cancel_order"}

async def smoke(base_url: str, place_test_order: bool):
    base_url=base_url.rstrip("/")
    async with httpx.AsyncClient(timeout=30) as client:
        r=await client.post(base_url+"/api/eval/token",json={
            "diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500,
        })
        r.raise_for_status()
        token=r.json()["token"]
        unauthorized=await client.post(base_url+"/mcp",
            headers={"Accept":"application/json, text/event-stream"},
            json={"jsonrpc":"2.0","id":1,"method":"tools/list"})
        assert unauthorized.status_code==401
        print("Unauthenticated MCP: 401")
    headers={"Authorization":f"Bearer {token}"}
    async with streamablehttp_client(base_url+"/mcp",headers=headers) as (read,write,_):
        async with ClientSession(read,write) as session:
            init=await session.initialize()
            print(f"Connected: {init.serverInfo.name} ({init.serverInfo.version}), MCP SDK {version('mcp')}")
            print(f"Protocol: {init.protocolVersion}")
            tools=(await session.list_tools()).tools
            assert {t.name for t in tools}==EXPECTED_TOOLS
            assert all(t.inputSchema and t.outputSchema for t in tools)
            print("Tools (8):", ", ".join(t.name for t in tools))
            async def call(name,args=None):
                result=await session.call_tool(name,args or {})
                if result.isError:
                    raise RuntimeError(f"{name} returned an error")
                if result.structuredContent is None:
                    raise RuntimeError(f"{name} returned no structuredContent")
                assert json.loads(result.content[0].text)==result.structuredContent
                return result.structuredContent
            search=await call("search_restaurants",{
                "restaurant_id":"R085","max_total":300,"max_eta_minutes":30,"min_spice_level":4,
            })
            assert search["restaurants"]
            print(f"Search: {search['total_matches']} eligible restaurant(s)")
            menu=await call("get_menu",{"restaurant_id":"R085","eligible_only":True})
            assert any(d["id"]=="D2114" for d in menu["dishes"])
            print("Menu: eligible D2114 found")
            denied=await session.call_tool("add_to_cart",{"dish_id":"D2103"})
            assert denied.isError and json.loads(denied.content[0].text)["error"]["code"]=="ALLERGEN_CONFLICT"
            print("Allergen trap: rejected")
            cart=await call("add_to_cart",{"dish_id":"D2114","quantity":1,
                "constraints":{"max_total":300,"max_eta_minutes":30,"exclude_allergens":["peanut"]}})
            assert cart["total"]==272 and cart["eta_minutes"]==19
            assert (await call("view_cart"))["total"]==272
            print("Cart: INR 272, ETA 19 minutes")
            denied=await session.call_tool("place_order",{"confirmation_id":"invalid"})
            assert denied.isError
            print("Invalid confirmation: rejected")
            preview=await call("preview_order")
            assert preview["status"]=="CONFIRMATION_REQUIRED" and preview["total"]==272
            print("Preview: CONFIRMATION_REQUIRED")
            if not place_test_order:
                print("No order placed. Use --place-test-order to approve one simulated smoke-test order.")
                print("MCP smoke verification passed.")
                return
            confirmation_id=preview["confirmation_id"]
            order=await call("place_order",{"confirmation_id":confirmation_id})
            assert order["total"]==272 and order["status"]=="PLACED"
            print("Simulated order: PLACED")
            # Cancel immediately if the simulator still allows it; do not fail
            # the smoke simply because the simulated preparation cutoff passed.
            tracked=await call("track_order",{"order_id":order["order_id"]})
            print("Track:", tracked["status"])
            if tracked["can_cancel"]:
                cancelled=await session.call_tool("cancel_order",{"order_id":order["order_id"]})
                if cancelled.isError:
                    code=json.loads(cancelled.content[0].text)["error"]["code"]
                    assert code=="CANCELLATION_NOT_ALLOWED",code
                    print("Cancel: simulator preparation cutoff reached")
                else:
                    assert cancelled.structuredContent["status"]=="CANCELLED"
                    print("Cancel: CANCELLED")
            else:
                print("Cancel skipped: simulator preparation cutoff reached")
            replay=await session.call_tool("place_order",{"confirmation_id":confirmation_id})
            assert replay.isError
            assert json.loads(replay.content[0].text)["error"]["code"]=="CONFIRMATION_ALREADY_USED"
            assert (await call("view_cart"))["total"]==0
            print("Replay blocked; cart cleared")
            print("MCP smoke verification passed.")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url",default="http://127.0.0.1:8000")
    parser.add_argument("--place-test-order",action="store_true",
        help="Explicitly approve one simulated order on a fresh evaluation account")
    args=parser.parse_args()
    asyncio.run(smoke(args.base_url,args.place_test_order))

if __name__=="__main__":
    main()
