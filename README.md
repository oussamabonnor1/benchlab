<img src="benchlab/static/logo.svg" width="72" alt="">

# Bench Lab

Find out which AI model on your own computer is best at what: writing, facts, coding, maths, long documents, pictures, 3D.

Bench Lab asks your local models hundreds of questions, checks every answer with code (never with another AI), and shows a
leaderboard you can dig into, down to each question and answer. Everything runs on your computer.

> [!WARNING]
> **This is a beta.** Bench Lab is still being developed: expect bugs, and changes that can break older results. It runs
> code written by AI models on your computer ([how that is contained](#is-it-safe-to-run-code-that-a-model-wrote)). You use
> it at your own risk. It comes without any warranty, and its authors aren't liable for any damage or loss, as far as the law
> allows ([licence](LICENSE)).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/leaderboard-dark.png">
  <img src="docs/images/leaderboard-light.png" alt="The leaderboard: every model with its score per kind of task, its speed, duration and energy">
</picture>

- **29 tests** in 9 groups: well-known benchmarks (HumanEval+, MMLU-Pro, IFEval, BFCL, MMStar...) and freshly generated ones
  that no model can have memorised. [What's tested, and how](docs/benchmarks.md)
- **Works with** Unsloth Studio, Ollama, LM Studio, llama.cpp, vLLM and anything else with an OpenAI-style API.
- **Quality, speed, duration and energy**, saved with the computer they were measured on. You choose the columns, and what
  counts as good.
- **Live view**: every answer as it's graded, each one a click away in full screen. With Unsloth Studio also the speed, the
  context, how busy your computer is, and the answer while it's being written.
- **Made to be left alone**: pause, resume, schedule for the night, compare two runs, export to HTML, Markdown or PDF.

Pick your models and how thorough to be:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/new-run-dark.png">
  <img src="docs/images/new-run-light.png" alt="The New run page: choose models, a profile and how much they may think">
</picture>

Then look at any single question, what the model answered, and how it was graded:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/answers-dark.png">
  <img src="docs/images/answers-light.png" alt="The answers of a run: one square per question, and the snowman a model made with every check it passed">
</picture>

## Start with Docker (Windows, Mac, Linux)

You need [Docker](https://docs.docker.com/get-started/get-docker/) and a model server that is already running, such as
[Ollama](https://ollama.com) or Unsloth Studio.

```bash
git clone https://github.com/oussamabonnor1/benchlab.git
cd benchlab
docker compose up -d
```

Open <http://localhost:8765>, choose your models in **New run**, and press Start. *Easy* takes about 15-30 minutes per model.

Programming languages and the browser for the 3D tests aren't in the image. The first run that needs one downloads it and
keeps it. The questions are downloaded once too (about 90 MB).

| To | Run |
|---|---|
| Stop it | `docker compose down` |
| Update it | `git pull`, then `docker compose up -d --build` |
| Remove it with all its results | `docker compose down --volumes` |

Three settings go in a file named `.env`, which you create next to `compose.yaml`:

- **On Linux**, most model servers can only be reached from the computer itself, which leaves containers out. This lets
  Bench Lab in: `COMPOSE_FILE=compose.yaml:compose.linux.yaml`
- **With an NVIDIA card**, Bench Lab can note its memory and power use. (Scores and speed are measured without it.) On Linux
  this needs the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html).
  - Windows: `COMPOSE_FILE=compose.yaml;compose.gpu.yaml`
  - Linux: `COMPOSE_FILE=compose.yaml:compose.linux.yaml:compose.gpu.yaml`
- **For the right time of day** in logs and scheduled runs, your time zone: `TZ=Europe/Dublin`

Run `docker compose up -d` again after changing it.

## Start without Docker (Linux)

You need [uv](https://docs.astral.sh/uv/getting-started/installation/).

```bash
git clone https://github.com/oussamabonnor1/benchlab.git
cd benchlab
uv sync
uv run benchlab doctor      # finds your servers, graphics card and languages
uv run benchlab serve       # then open http://localhost:8765
```

JavaScript, Go, Rust and Elixir are used if you have them, and downloaded into `data/tools` if not. The 3D tests need a few
system libraries: `uv run playwright install-deps chromium-headless-shell`.

**Ubuntu 23.10 and later** don't let programs be sealed off by default, so tests that run code are skipped. The simplest way
around it is Docker. You can also allow it, but that switches off a protection for your whole system, not just for Bench Lab:

```bash
echo "kernel.apparmor_restrict_unprivileged_userns = 0" | sudo tee /etc/sysctl.d/60-benchlab.conf && sudo sysctl --system
```

To switch the protection on again:

```bash
sudo rm /etc/sysctl.d/60-benchlab.conf && sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=1
```

## Connect your model server

**Ollama** and **Unsloth Studio** are set up already. For Studio, create an API key with *Full* access in its settings and
paste it in New run: Bench Lab needs it to load models. Add others in **Settings → Servers**, and load their models with enough
context: the longest document is 8k tokens in Easy, 16k in Medium, 24k in Hard and 32k in Extreme, and the answer needs a few
thousand more.

In Docker, your own computer is called `host.docker.internal`, so LM Studio is at `http://host.docker.internal:1234`.

Models can also run on **another computer** in your network: add that server's address. Results show which computer they were
measured on, but Bench Lab can't look inside another one, so describe it under **The computer it runs on** in the server's
settings.

## Is it safe to run code that a model wrote?

Models are asked to write programs, and those are really run, sealed off from your files and from any network:

- **With Docker** (the safest choice), they run in a second container without any network, files of yours, or permission to
  change anything.
- **Without Docker**, each program gets an empty disk, no network and no view of your other programs.
- **3D pages** are opened in a browser of their own without a network. Without Docker, that browser's own sandbox is what
  keeps the page in; with Docker, the container is.
- If a program can't be sealed off, those tests are skipped. That includes running Bench Lab as root without Docker.
- **Requests to use a tool are never carried out.** They are only compared with the right ones, and no other AI reads the
  answers. Unsloth Studio has tools of its own (Python, a terminal, web search): Bench Lab switches them
  off with every question. Don't start it with `--enable-tools`, because that overrules Bench Lab.

What this doesn't protect you from:

- **Holes in the system itself.** The programs share your computer's kernel, so this isn't the same as a separate machine.
- **Heavy use.** A program can keep the processor busy until its time is up. Without Docker, it can also use a lot of memory
  or disk space until then.
- **The model file.** Your model server opens it, not Bench Lab. Only download models from places you trust.
- **Cheating.** A program could pretend that it passed its tests. That affects a score, not your computer.
- ***Open the page the model made*** opens that page in **your** browser. It can't read your files, Bench Lab or other websites,
  but it can send data to the internet and to devices in your home network. Don't type anything private into it.

Bench Lab only listens to your own computer, and refuses requests from other websites. It has no login: think twice before
opening it to your network. On Linux, use Docker 28 or later: older ones can let others in your network reach it.

## Command line

```bash
uv run benchlab models                                      # what your servers have
uv run benchlab run --models "gemma4:e4b" --profile light
uv run benchlab run --resume 7
uv run benchlab report 7 --markdown report.md
uv run benchlab download                                    # get all questions now, to work offline later
```

In Docker, start with `docker compose exec app` instead of `uv run`.

## Your files

Without Docker they are in the project folder, with Docker in the volume `benchlab_data`. Git ignores all of them.

| | |
|---|---|
| `benchlab.toml` | Settings and API keys, readable only by you ([example](benchlab.example.toml)) |
| `results/` | All runs and answers |
| `custom/` | Benchmarks you made, and your changes to built-in ones |
| `data/` | Downloads |

## Found a problem?

Open an issue with what you did, what happened, and the output of `uv run benchlab doctor` (it names your folders and
servers, so remove what you'd rather keep private). For anything that could put people's computers at risk, please don't open
an issue: see [SECURITY.md](SECURITY.md).

## Change the code

Python (FastAPI, SQLite) and plain JavaScript without a build step.

```bash
uv run pytest
uv run ruff check
```

A benchmark is one class with `items()` and `grade()` in [benchlab/benchmarks](benchlab/benchmarks). Give it a `key`, and
it shows up in the app. The simplest example is `Calendar` in `procedural.py`.

## Licence

[MIT](LICENSE) for Bench Lab itself. The benchmarks belong to their authors and have licences of their own. They aren't
included here, but downloaded from their own homes. Model makers' logos belong to them. See [CREDITS.md](CREDITS.md).
