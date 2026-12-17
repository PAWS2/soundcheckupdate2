"""Double-click starter: asks the questions, then runs Sound Check."""
import sys

models = ("XR12", "XR16", "XR18", "X18", "MR12", "MR18")
print("No mixer to hand? Type  mic  to do a quick sound check with this Mac's microphone, or press Return for the demo.")
ip = input("Mixer IP address (or mic, or Return for demo): ").strip() or "demo"
model = "XR18"
if ip not in ("demo", "mic"):
    model = ""
    while model not in models:
        model = input(f"Mixer model {', '.join(models)}: ").strip().upper()
phone = input("Use an iPhone or iPad too? (y/n): ").strip().lower() == "y"
sys.argv = ["soundcheck", ip, model] + (["--lan"] if phone else [])
print("Keep this window open. Close it to quit.")
import soundcheck
