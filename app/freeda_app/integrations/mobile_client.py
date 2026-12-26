"""Mobile WebSocket Bridge: exposes Freeda's assistant to the phone app."""
import asyncio
import json
import os
import sys
import websockets

# Import your existing Freeda logic
try:
    from freeda_app.runtime import assistant
    from freeda_app.runtime.local_qwen_client import LocalLMClient
except ImportError as e:
    print(f"Could not import Freeda modules: {e}")
    print("Make sure you run this from the ~/freeda-ai directory.")
    sys.exit(1)

# Configuration
PORT = 18789
TOKEN = os.environ.get("FREEDA_MOBILE_TOKEN", "freeda-dev-token-12345")

# Initialize the client
try:
    client = LocalLMClient()
    assistant.configure(client=client)
except Exception as e:
    print(f"Failed to initialize LocalLMClient: {e}")
    client = None

async def handle_client(websocket):
    print(f"[bridge] Client connected from {websocket.remote_address}")
    
    try:
        async for message in websocket:
            try:
                data = json.loads(message)
            except json.JSONDecodeError:
                continue
                
            # 1. Handshake
            if data.get("type") == "connect":
                if data.get("token") != TOKEN:
                    await websocket.send(json.dumps({"type": "res", "id": data.get("id"), "ok": False, "error": "Invalid token"}))
                    await websocket.close()
                    return
                await websocket.send(json.dumps({"type": "res", "id": data.get("id"), "ok": True, "result": {"status": "connected"}}))
                print("[bridge] Authenticated successfully")
                continue

            # 2. Chat
            if data.get("type") == "req" and data.get("method") == "chat.send":
                req_id = data.get("id")
                text = data.get("params", {}).get("message", "")
                
                if not text:
                    continue

                print(f"[bridge] Prompt: {text}")

                # We need to bridge assistant.ask's synchronous events to async websocket sends.
                # We use a queue to safely pass events from the worker thread to the asyncio loop.
                loop = asyncio.get_running_loop()
                queue = asyncio.Queue()

                def on_event(kind, payload):
                    # This is called from assistant.py's background threads
                    loop.call_soon_threadsafe(queue.put_nowait, (kind, payload))

                # Run the blocking ask in a thread so we don't block the websocket
                def run_ask():
                    try:
                        res = assistant.ask(text, source="mobile")
                        loop.call_soon_threadsafe(queue.put_nowait, ("done", res))
                    except Exception as e:
                        loop.call_soon_threadsafe(queue.put_nowait, ("error", str(e)))

                asyncio.create_task(asyncio.to_thread(run_ask))

                # Stream events to the client as they happen
                while True:
                    kind, payload = await queue.get()
                    
                    if kind == "done":
                        reply = payload.get("reply", "")
                        error = payload.get("error")
                        await websocket.send(json.dumps({
                            "type": "res",
                            "id": req_id,
                            "ok": error is None,
                            "result": {"reply": reply},
                            "error": error
                        }))
                        break
                        
                    elif kind == "error":
                        await websocket.send(json.dumps({
                            "type": "res",
                            "id": req_id,
                            "ok": False,
                            "error": payload
                        }))
                        break
                        
                    else:
                        # Forward reasoning, tool calls, and text chunks directly
                        await websocket.send(json.dumps({
                            "type": "event",
                            "id": req_id,
                            "name": kind,
                            "data": payload
                        }))

    except websockets.exceptions.ConnectionClosed:
        print("[bridge] Client disconnected")
    except Exception as e:
        print(f"[bridge] Error: {e}")

async def main():
    # Bind to 0.0.0.0 so your phone on the same Wi-Fi can connect
    async with websockets.serve(handle_client, "0.0.0.0", PORT):
        print(f"\n⚡ Freeda Mobile Bridge running on ws://0.0.0.0:{PORT}")
        print(f"🔑 Token: {TOKEN}")
        print("Ensure your phone is on the same Wi-Fi and use your Mac's LAN IP.")
        print("Press Ctrl+C to stop.\n")
        await asyncio.Future()  # run forever

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
