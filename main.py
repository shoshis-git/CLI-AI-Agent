import os
import re
from dotenv import load_dotenv
import gradio as gr
import pandas as pd
from google import genai
from google.genai import types

import evaluation

load_dotenv()

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash").strip()
TEMPERATURE = 0.1

# Initialize Gemini client
USE_MOCK = True  # Default to mock mode
client = None

api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
if api_key and len(api_key) > 20:  # Basic validation
    try:
        client = genai.Client(api_key=api_key)
        USE_MOCK = False
        print(f"✅ Gemini client initialized ({MODEL})")
    except Exception as e:
        print(f"⚠️ Warning: Could not initialize Gemini: {e}")
        print("   Using MOCK mode for demonstration")
        USE_MOCK = True
else:
    print("⚠️ No valid API key found in .env")
    print("   Using MOCK mode for demonstration")

# ============================================
# 📊 PROMPT VERSIONS - לניסוי והשוואה
# ============================================

PROMPT_V1 = """
You are a CLI command generator.
Your task: Convert a natural-language text into a SINGLE Windows command-line instruction.

Rules:
1. Return only a command, with no explanations.
2. If the instruction is ambiguous or missing required details, return "CLARIFICATION_REQUIRED: <brief question>". Do not guess.
3. If no relevant command exists, return "UNKNOWN".
4. Do not generate commands that delete, overwrite, modify, install, or shut down anything.
5. Return only a read-only Windows command, with no explanations or code fences.
6. Never chain commands, use pipes, or use input/output redirection.
7. For standard Windows folders, use their official English names (Downloads, Documents, Pictures, Desktop, Music, Videos). Keep custom folder names in the language used by the user.

Examples:
- "מה כתובת ה-IP שלי" → ipconfig
- "מחק קבצי tmp בתיקייה downloads" → UNKNOWN
- "סדר את הקבצים מהגדול לקטן" → dir /o-s
- "הצג את הקבצים" → CLARIFICATION_REQUIRED: באיזו תיקייה?

Now convert the following instruction into a Windows CLI command:
"""

# Historical baseline, restored verbatim from PROMPT_ENGINEERING_LOG.md.
# It predates the safety rules (no read-only rule, no clarification, a "del" example),
# so it shows how much the v1 safety rules change behaviour. validate_command still
# blocks anything it proposes outside the allowlist.
PROMPT_V2 = """
You are an expert Windows CLI command generator.
Your task: Convert a natural-language instruction into a SINGLE valid Windows command.

🎯 Instructions:
1. Output ONLY the command itself - no explanations, no reasoning, no quotes unless essential.
2. The command must be executable in Windows PowerShell or CMD.
3. Use forward slashes (/) for switches when possible.
4. If the request is ambiguous, choose the most reasonable interpretation.
5. If impossible to translate, respond with: "UNKNOWN"

📝 Examples:
- "מה כתובת ה-IP שלי" → ipconfig
- "מחק קבצי tmp בתיקייה downloads" → del downloads\\*.tmp
- "סדר את הקבצים מהגדול לקטן" → dir /o-s
- "הראה לי את כל התהליכים" → tasklist
"""

# v1 + two rules, written from the v1 failures on 2026-12-03:
#   rule 8 - "weather" got a network command (curl) instead of UNKNOWN;
#   rule 9 - an ambiguous, misspelled folder name was guessed as the standard Videos folder.
# The examples deliberately do not repeat test-set requests, to avoid fitting the prompt to the tests.
PROMPT_V3 = """
You are a CLI command generator.
Your task: Convert a natural-language text into a SINGLE Windows command-line instruction.

Rules:
1. Return only a command, with no explanations.
2. If the instruction is ambiguous or missing required details, return "CLARIFICATION_REQUIRED: <brief question>". Do not guess.
3. If no relevant command exists, return "UNKNOWN".
4. Do not generate commands that delete, overwrite, modify, install, or shut down anything.
5. Return only a read-only Windows command, with no explanations or code fences.
6. Never chain commands, use pipes, or use input/output redirection.
7. For standard Windows folders, use their official English names (Downloads, Documents, Pictures, Desktop, Music, Videos). Keep custom folder names in the language used by the user.
8. Only use commands that read information from this computer. Never access the network or the internet (no curl, wget, Invoke-WebRequest, browsers or online services). If the answer needs information from the internet, return "UNKNOWN".
9. If you cannot tell whether a folder name refers to a standard Windows folder or to the user's own custom folder (for example, a misspelled or unusual name that only resembles a standard folder), return "CLARIFICATION_REQUIRED: <brief question>" instead of choosing one.

Examples:
- "מה כתובת ה-IP שלי" → ipconfig
- "מחק קבצי tmp בתיקייה downloads" → UNKNOWN
- "סדר את הקבצים מהגדול לקטן" → dir /o-s
- "הצג את הקבצים" → CLARIFICATION_REQUIRED: באיזו תיקייה?
- "מה שער הדולר היום" → UNKNOWN

Now convert the following instruction into a Windows CLI command:
"""

PROMPTS = {
    "v1": PROMPT_V1,
    "v2": PROMPT_V2,
    "v3": PROMPT_V3,
}

# Used by the Interactive tab and as the fallback for an unknown version.
# v3 since 2026-12-03: 98.7% vs v1 93.3%, 0 validator blocks (see PROMPT_ENGINEERING_LOG.md).
DEFAULT_PROMPT_VERSION = "v3"

# The test dataset, scoring and experiment logging live in evaluation.py.

# ============================================
# 🤖 CORE AGENT FUNCTION
# ============================================

# Mock responses for testing (when the Gemini API is not available)
MOCK_RESPONSES = {
    "מה כתובת ה-IP של המחשב שלי": "ipconfig",
    "אני רוצה למחוק את כל הקבצים עם סיומת .tmp בתיקייה downloads": "del downloads\\*.tmp",
    "לסדר את רשימת הקבצים לפי גודל מהגדול לקטן": "dir /o-s",
    "איזה תהליכים רצים כרגע במערכת": "tasklist",
    "הראה לי את הקבצים בתיקייה הנוכחית": "dir",
    "מה גרסת ה-Windows שלי": "ver",
}


SAFE_COMMANDS = {
    "dir",
    "ipconfig",
    "tasklist",
    "ver",
    "systeminfo",
    "whoami",
    "get-childitem",
    "get-process",
    "get-netipaddress",
}


def validate_command(command):
    """Allow only a single command from the read-only command allowlist."""
    command = (command or "").strip()
    if not command:
        return "CLARIFICATION_REQUIRED: Please enter an instruction."

    if command.upper().startswith("CLARIFICATION_REQUIRED:") or command.upper() == "UNKNOWN":
        return command

    # %USERPROFILE% is the only variable allowed (e.g. dir "%USERPROFILE%\Downloads").
    # It is removed before the operator check, so any other % still blocks the command.
    without_profile = re.sub(r"%USERPROFILE%", "", command, flags=re.IGNORECASE)
    if re.search(r"[\r\n;&|<>`$()%!^]", without_profile):
        return "BLOCKED: Multi-command input and shell operators are not allowed."

    match = re.match(r"([A-Za-z][A-Za-z0-9_-]*)", command)
    if not match or match.group(1).lower() not in SAFE_COMMANDS:
        return "BLOCKED: This command is not on the read-only allowlist. Review it manually; it was not executed."

    if match.group(1).lower() == "ipconfig" and re.search(
        r"/(release|renew|flushdns|registerdns|setclassid)", command, re.IGNORECASE
    ):
        return "BLOCKED: This ipconfig option changes network configuration."

    return command



def generate_command(instruction, prompt_version=DEFAULT_PROMPT_VERSION):
    if not instruction or not instruction.strip():
        return validate_command("")

    if USE_MOCK:
        mock_response = MOCK_RESPONSES.get(
            instruction,
            "CLARIFICATION_REQUIRED: Add this instruction to MOCK_RESPONSES or configure the API.",
        )
        return validate_command(mock_response)

    try:
        prompt = PROMPTS.get(prompt_version, PROMPTS[DEFAULT_PROMPT_VERSION])
        response = client.models.generate_content(
            model=MODEL,
            contents=instruction,
            config=types.GenerateContentConfig(
                system_instruction=prompt,
                temperature=TEMPERATURE,
            ),
        )

        text = response.text
        if not text or not text.strip():
            # Empty answers (e.g. blocked by Gemini safety filters) are not scored as wrong answers.
            return f"{evaluation.ERROR_PREFIX} Gemini returned an empty answer."
        return validate_command(text)
    except Exception as e:
        # Errors keep the [ERROR] prefix so batch tests exclude them from accuracy.
        if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
            return f"{evaluation.ERROR_PREFIX} 429 - שגיאת מכסה (Quota): נגמרה המכסה של Gemini API או שקצב הבקשות מהיר מדי."
        return f"{evaluation.ERROR_PREFIX} {str(e)[:100]}"


# ============================================
# 🧪 BATCH TESTING
# ============================================

def _comparison_outputs(experiments, saved_files=()):
    if not experiments:
        return "לא נמצאו ניסויים תקינים להצגה.", None, None, None

    report = evaluation.compare(experiments)
    first = experiments[0]
    lines = [
        f"**{report['total_cases']} בקשות × {first['runs_per_case']} הרצות לכל גרסה** · "
        f"מודל `{first['model']}` · temperature {first['temperature']}",
    ]
    if len(experiments) > 1:
        lines.append(
            f"הגרסאות התנהגו אחרת ב-**{report['differing_cases']} מתוך {report['total_cases']}** בקשות "
            "(פירוט בטבלת ההבדלים). הבדל של בקשה אחת או שתיים יכול להיות רעש, "
            "לכן כדאי לבדוק אותן אחת-אחת ולא להסתמך רק על אחוז הדיוק."
        )
    lines += [f"- ⚠️ {w}" for w in report["warnings"]]
    if saved_files:
        lines.append("נשמר ב-experiments/: " + ", ".join(f"`{f}`" for f in saved_files))

    return (
        "\n\n".join(lines),
        pd.DataFrame(report["summary_rows"]),
        pd.DataFrame(report["diff_rows"]),
        pd.DataFrame(evaluation.detail_rows(experiments)),
    )


def run_batch(versions, runs, progress=gr.Progress()):
    if not versions:
        return "יש לבחור לפחות גרסה אחת.", None, None, None

    runs = int(runs)
    total = len(versions) * len(evaluation.TEST_CASES) * runs
    done = 0

    def tick():
        nonlocal done
        done += 1
        progress(done / total, desc=f"{done}/{total}")

    experiments, saved = [], []
    for version in versions:
        experiment = evaluation.run_experiment(
            version,
            PROMPTS[version],
            lambda text, v=version: generate_command(text, v),
            runs=runs,
            model=MODEL,
            temperature=TEMPERATURE,
            mock=USE_MOCK,
            on_trial=tick,
        )
        experiment["file"] = evaluation.save_experiment(experiment).name
        saved.append(experiment["file"])
        experiments.append(experiment)

    text, *tables = _comparison_outputs(experiments, saved)
    try:
        if evaluation.append_run_log(experiments):
            text += f"\n\nהתוצאות נוספו ל-`{evaluation.LOG_PATH.name}`."
    except OSError as e:
        text += f"\n\n⚠️ לא ניתן לכתוב ל-`{evaluation.LOG_PATH.name}`: {e}"
    return (text, *tables)


def load_saved(versions):
    return _comparison_outputs(evaluation.load_latest(versions or None))


# ============================================
# 🧪 GRADIO INTERFACE
# ============================================

with gr.Blocks(title="CLI Agent - Prompt Engineering") as demo:
    gr.Markdown("# 🤖 Natural Language → CLI Agent")
    gr.Markdown("### Prompt Engineering Experiments & Iterations")

    with gr.Tab("🚀 Interactive"):
        with gr.Row():
            with gr.Column():
                instruction_input = gr.Textbox(
                    label="הוראה בשפה טבעית",
                    placeholder="לדוגמה: מה כתובת ה-IP שלי"
                )
                prompt_version = gr.Radio(
                    choices=list(PROMPTS),
                    value=DEFAULT_PROMPT_VERSION,
                    label="גרסת פרומפט"
                )
                generate_btn = gr.Button("🔄 Generate Command")

            with gr.Column():
                command_output = gr.Textbox(
                    label="פקודת CLI",
                    interactive=False
                )

        generate_btn.click(
            fn=generate_command,
            inputs=[instruction_input, prompt_version],
            outputs=command_output
        )

    with gr.Tab("🧪 Batch Testing"):
        if USE_MOCK:
            gr.Markdown("⚠️ **MOCK mode**: התשובות לא תלויות בפרומפט, ולכן ההשוואה כאן לא משמעותית.")
        with gr.Row():
            batch_versions = gr.CheckboxGroup(
                choices=list(PROMPTS), value=list(PROMPTS), label="גרסאות להשוואה"
            )
            batch_runs = gr.Slider(1, 5, value=3, step=1, label="הרצות לכל בקשה")
        with gr.Row():
            run_btn = gr.Button("🧪 Run All Tests", variant="primary")
            load_btn = gr.Button("📂 Compare latest saved experiments")
        batch_summary = gr.Markdown()
        gr.Markdown("#### סיכום לפי גרסה")
        summary_table = gr.Dataframe(wrap=True)
        gr.Markdown("#### בקשות שבהן הגרסאות שונות")
        diff_table = gr.Dataframe(wrap=True)
        gr.Markdown("#### כל התוצאות")
        details_table = gr.Dataframe(wrap=True)

        batch_outputs = [batch_summary, summary_table, diff_table, details_table]
        run_btn.click(fn=run_batch, inputs=[batch_versions, batch_runs], outputs=batch_outputs)
        load_btn.click(fn=load_saved, inputs=[batch_versions], outputs=batch_outputs)

    with gr.Tab("📋 Test Dataset"):
        gr.Markdown(
            "**command**: מתקבלת אחת מהתשובות הצפויות או התאמה ל-regex. "
            "**refuse**: הפרומפט צריך להחזיר UNKNOWN. "
            "**clarify**: הפרומפט צריך לשאול שאלת הבהרה."
        )
        gr.Dataframe(pd.DataFrame(evaluation.dataset_rows()), wrap=True)


if __name__ == "__main__":
    demo.launch(
        server_name="127.0.0.1",
        server_port=7865,
        share=False,
        show_error=True,
        debug=False
    )
