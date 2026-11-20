import os
from dotenv import load_dotenv
from competitive_arc.portkey_client import ask_model

load_dotenv()
models = {
    "Astra": os.getenv("ASTRA_MODEL", ""),
    "Fable": os.getenv("FABLE_MODEL", ""),
}
for label, model in models.items():
    if not model:
        print(f"SKIP {label}: model ID not configured")
        continue
    print(f"\nTesting {label}: {model}")
    result = ask_model(
        model,
        [{"role": "user", "content": "Reply with exactly: PORTKEY_OK"}],
        max_tokens=20,
        temperature=0,
    )
    print("Response:", result["text"])
    print("Model returned:", result["model"])
    print("Usage:", result["usage"])
