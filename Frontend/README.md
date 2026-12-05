# 🖥️ Vakriti Operator Console

React 19 + TypeScript + Vite console that sits beside the live conversation at the CSC counter.

- 🎙️ **Live transcript**: citizen and Vakriti turns, with spoken corrections highlighted
- 🤖 **Agent action timeline**: every tool call, its result and its latency
- 🗂️ **Case card**: beneficiary, scheme, hospital, package, claim, documents, ARN
- 🧑‍💼 **Human checkpoints**: OTP entry, affidavit approval, escalation, the 15 s undo
- 📊 **KPIs**: cases today, % steps automated, checkpoints, p50/p95 latency

Mic audio is captured with a PCM AudioWorklet (`public/pcm-worklet.js`) and streamed over WebSocket.

## Run

```bash
npm install
npm run dev        # http://localhost:5173, proxies /api and /ws to the backend on :8080
npm run build      # outputs dist/, which the backend serves in production
```

Start the backend first (`cd ../Backend && make dev` starts both). See [Docs/SETUP.md](../Docs/SETUP.md).
