<div align="center">

# 🤖 Helen — Your AI Voice Assistant

**Talk to your computer like you'd talk to a friend.**
Helen listens, answers out loud, remembers you, and gets things done.

![Next.js](https://img.shields.io/badge/Next.js-15-black?logo=next.js)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)
![LiveKit](https://img.shields.io/badge/LiveKit-Agents-FF6B6B)
![Gemini](https://img.shields.io/badge/Google-Gemini_Live-4285F4?logo=google&logoColor=white)

<img src=".github/assets/readme-hero-dark.webp" alt="Helen AI Assistant" width="720" />

</div>

---

## ✨ What is Helen?

Helen is a **real-time voice assistant** with a futuristic, sci-fi style dashboard. You press start and simply speak. Helen hears you, thinks, and replies in a natural voice within about **3 seconds**.

She can do more than chat. Helen can check the weather, tell you the time where you are, search the web, and open apps, folders, or files on your Windows PC. She also **remembers things about you** between conversations, so she gets more personal over time.

## 🎯 What Helen can do

| | Feature | Example |
|---|---|---|
| 🎙️ | **Voice conversations** | Just talk; Helen talks back |
| 🌦️ | **Live weather** | "What's the weather in Delhi?" |
| 🕐 | **Local date and time** | "What time is it?" |
| 🔎 | **Web search** | "Who won the match yesterday?" |
| 🖥️ | **Open apps and files** | "Open Chrome" · "Open my project report" |
| 🧠 | **Long-term memory** | Remembers your name, likes and past chats |
| 🌐 | **Many languages** | English, Hindi, Hinglish and more |
| 🛸 | **Sci-fi dashboard** | Glowing rings, live status, chat transcript |

## ⚡ Speed: from 12 seconds to 3

At first, Helen got slower with every question. After measuring the problem with a custom test bot, the fix was to send audio to the AI **only while you are speaking** and to tell it clearly when you've stopped.

| | Typical reply time | Missed replies |
|---|---|---|
| Before | 12.0 s | 5 out of 16 |
| **After** | **3.1 s** | **0 out of 16** |

## 🧩 How it works

```mermaid
flowchart LR
    A[🧑 You speak] --> B[🌐 Helen web app]
    B -- live audio --> C[📡 LiveKit]
    C --> D[🐍 Helen agent]
    D <--> E[✨ Gemini AI]
    D <--> F[🛠️ Tools: weather, search, open apps]
    D <--> G[🧠 Memory]
    D -- spoken reply --> C --> B --> H[🔊 You hear Helen]
```

1. The **web app** captures your voice and plays Helen's replies.
2. **LiveKit** carries the audio both ways in real time.
3. The **Helen agent** (Python) passes your voice to **Google Gemini**, which understands it and replies in speech.
4. When needed, Gemini asks Helen to use a **tool** (weather, search, open a file) and uses the answer in its reply.
5. Each conversation is saved to **memory**, so Helen remembers you next time.

## 🛠️ Built with

- **Frontend:** Next.js, React, TypeScript, Tailwind CSS, Framer Motion
- **Voice and AI:** LiveKit Agents, Google Gemini Live (OpenAI Realtime also supported)
- **Memory:** Mem0
- **Tools:** OpenWeather, Google Search, Windows desktop automation

## 🚀 Run it yourself

```bash
# 1. Backend (Python agent)
python -m venv venv
venv\Scripts\activate            # Mac/Linux: source venv/bin/activate
pip install -r Helen_code/requirements.txt
python Helen_code/agent.py dev

# 2. Frontend (in a second terminal)
pnpm install
pnpm dev
```

Open **http://localhost:3000**. The first time, a setup page asks for your API keys (LiveKit, Google Gemini, and optionally Mem0 and OpenWeather). Then press start and say hello. 👋

## 📚 More details

- Full technical documentation: [`docs/TECHNICAL.md`](docs/TECHNICAL.md)
- Speed investigation and test results: [`Helen_code/benchmarks/README.md`](Helen_code/benchmarks/README.md)

---

<div align="center">

Made with 💙 by **Ekansh Singh** · [GitHub](https://github.com/ekansh2010) · [LinkedIn](https://www.linkedin.com/in/ekansh-singh-005887289/)

</div>
