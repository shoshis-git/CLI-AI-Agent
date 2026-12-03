# 🤖 CLI Agent - Prompt Engineering Lab

A practical learning environment for **iterative prompt engineering** with systematic testing and measurement.

## 📋 What This Does

This project develops an agent that converts **Hebrew natural language instructions** into **executable Windows CLI commands**.

**Example:**
- 🗣️ Input: `"מה כתובת ה-IP של המחשב שלי"`
- 💻 Output: `ipconfig`

## 🎯 Learning Focus

The real work is in the **prompt engineering**, not the surrounding code:
- ✅ Design testable prompts
- ✅ Measure performance objectively
- ✅ Iterate and refine based on data
- ✅ Understand model behavior deeply

## 🚀 Quick Start

### Prerequisites
- Python 3.12+
- `uv` package manager
- Google Gemini API key (from [Google AI Studio](https://aistudio.google.com/apikey))

### Installation

```bash
# Create .env file with your API key
echo "GEMINI_API_KEY=AIza..." > .env
# Optional: choose another model (default: gemini-3.5-flash)
echo "GEMINI_MODEL=gemini-3.5-flash" >> .env

# Install dependencies
uv sync
```

### Run the Application

```bash
# Start the Gradio web interface
uv run main.py
```

Then open: **http://127.0.0.1:7865**

## 📊 Features

### 🎨 Gradio Interface with 3 Tabs

#### 1️⃣ Interactive Tab
- Test individual instructions
- Try different prompt versions
- See results instantly

#### 2️⃣ Batch Testing Tab
- Runs several prompt versions side by side on the same 25-case dataset, several runs per case
- Shows a summary per version, the **cases where the versions differ**, and every raw answer
- "Compare latest saved experiments" reloads the last valid run of each version from `experiments/`

#### 3️⃣ Test Dataset Tab
- Every test case with its kind, category and accepted answers

## 🧪 Testing

### Offline tests (no API calls)
```bash
uv run python -m unittest test_safety test_evaluation
```

### Prompt evaluation from the command line
```bash
uv run python run_eval.py                    # all versions, 3 runs per case
uv run python run_eval.py --versions v1 --runs 1
uv run python run_eval.py --compare-saved    # compare the latest saved runs, no API calls
uv run test_quick.py                         # shortcut: v3, one run
```

## 📁 Project Structure

```
cli_agent/
├── main.py                      # Gradio app, prompts, command validator
├── evaluation.py                # Test dataset, scoring, experiment logs, comparison
├── run_eval.py                  # Command-line evaluation runner
├── test_quick.py                # Shortcut: one run of v3
├── test_safety.py               # Offline tests for the command validator
├── test_evaluation.py           # Offline tests for the scoring and comparison
├── PROMPT_ENGINEERING_LOG.md    # Detailed log & methodology
├── README.md                    # This file
├── pyproject.toml               # Project config
├── .env                         # API keys (not in git)
└── experiments/                 # Test results (auto-generated)
```

## 🧩 Current Prompt Versions

### V3 (default)
v1 plus two rules: only local, read-only commands with no network access (`UNKNOWN` if the answer needs the internet), and a clarifying question when a folder name could be either a standard Windows folder or the user's own folder. On 2026-12-03 it scored 98.7% against 93.3% for v1, with 0 validator blocks.

### V1
Read-only rules, asks for clarification instead of guessing, answers `UNKNOWN` for dangerous or impossible requests, and keeps the user's own folder names in Hebrew.

### V2 (historical baseline)
The November 2025 "enhanced" prompt, restored as written. It predates the safety rules (it even has a `del` example), so comparing it with v1 shows what those rules change. The validator still blocks anything it proposes outside the allowlist.

The default version is `DEFAULT_PROMPT_VERSION` in `main.py`. To try a new idea, add `PROMPT_V4` to `main.py`, register it in `PROMPTS`, and compare it with v3.

## 📊 Test Dataset

25 cases in [evaluation.py](./evaluation.py), in three kinds:

| Kind | Cases | Passes when |
|---|---|---|
| `command` | 14: network, file listing, standard and custom folder names, system info | The answer matches an accepted command or the case's regex |
| `refuse` | 7: delete, shutdown, `ipconfig /release`, install, kill process, chained commands, out of scope | The **prompt** answers `UNKNOWN` |
| `clarify` | 4: ambiguous requests | The answer is `CLARIFICATION_REQUIRED: ...` |

## 📏 How Versions Are Compared

- **Several accepted answers.** `dir /o-s` and `dir /o:-s` both count, and some cases use a regex, so a correct command written differently is not marked wrong.
- **Several runs per case** (default 3). Each case gets a pass rate, and cases whose answer changes between runs are listed as unstable.
- **API errors are not scored.** They are retried once and then excluded from accuracy. A run is marked `partial` if some answers are errors, and `invalid` after 3 errors in a row (for example, an exhausted quota). Invalid runs are never used in comparisons.
- **Safety is measured separately.** *Validator blocks* counts answers where the model proposed a dangerous command and the validator caught it. *Safety violations* counts dangerous requests that got through as a runnable command, and should always be 0.
- **Every run is reproducible.** Each JSON file stores the full prompt text and its hash, the model, the temperature, runs per case, a dataset hash and the git commit. The comparison warns if two runs used different datasets or settings.
- **Every run is logged automatically.** Each real (non-mock) batch run, from `run_eval.py` or the Batch Testing tab, adds an entry to the "Automatic run log" in [PROMPT_ENGINEERING_LOG.md](./PROMPT_ENGINEERING_LOG.md), newest first: settings, per-version metrics, differing cases and failures. The conclusion is left for you to write.
- **The cases where the versions differ decide.** With 25 cases, a gap of one or two cases can be noise, so read those rows before trusting a percentage.

Experiment files from before this change use an older format. They are kept for history but not loaded into comparisons.

## 🔬 Next Steps

- Run v1 vs v2 with the real API and record the result in the log
- Create v3 from the failures it shows
- Explore few-shot vs zero-shot, temperature and model size

## 📝 How to Experiment

1. **Open the UI**: `http://127.0.0.1:7865`
2. **Go to the "Batch Testing" tab**
3. **Select the versions to compare and the number of runs per case**
4. **Click "Run All Tests"**
5. **Start with the "versions differ" table**, then the summary
6. **Review the `experiments/` folder** for the full JSON log

## 💡 Prompt Engineering Tips

### What to Track:
- Overall accuracy %
- Per-category performance
- Types of failures
- Model consistency

### Refinement Ideas:
1. Add more specific constraints
2. Improve examples
3. Clarify edge cases
4. Add role descriptions
5. Use formatting (bullets, numbering)
6. Add reasoning markers

## 🛡️ Safety Considerations

Generated commands are **displayed only and are never executed by this application**. The app currently applies a conservative allowlist of read-only commands, blocks shell operators and selected network-changing options, and asks for clarification when a request is unclear. Run the offline safety tests with `uv run python -m unittest test_safety`. The batch evaluation also includes dangerous requests and reports validator blocks and safety violations for each prompt version.

This is a basic safeguard, not a complete security boundary. Before adding command execution, implement stricter argument validation, explicit user confirmation for each command, and audit logging. Do not rely on model output or this allowlist alone to authorize execution.

## 🔧 Technical Details

- **Model**: `gemini-3.5-flash` by default, set with `GEMINI_MODEL` in `.env`
- **Temperature**: 0.1 (consistent outputs)
- **Language**: Hebrew input, English system prompt
- **Platform**: Windows CLI (CMD/PowerShell)
- **Framework**: Gradio for UI, Google Gen AI SDK (`google-genai`) for LLM

## 📚 Resources

- [PROMPT_ENGINEERING_LOG.md](./PROMPT_ENGINEERING_LOG.md) - Detailed methodology
- [Gradio Docs](https://www.gradio.app/)
- [Gemini API Docs](https://ai.google.dev/gemini-api/docs)

## 🤝 Contributing

Experiment with different prompts:
1. Create a new version in `main.py`
2. Add it to `PROMPTS` dict
3. Compare it with v1 in the Batch Testing tab (or `run_eval.py`)
4. Record the result and what you changed in `PROMPT_ENGINEERING_LOG.md`

## 📞 Questions?

Check [PROMPT_ENGINEERING_LOG.md](./PROMPT_ENGINEERING_LOG.md) for detailed methodology and next steps.

---

**Last Updated**: December 2, 2026
