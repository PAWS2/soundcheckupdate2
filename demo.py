"""Try Sound Check with no mixer and no sound card: python3 demo.py"""
import sys
sys.argv = ["soundcheck", "demo", "XR18"]
print("Demo mode. Keep this window open, and close it to quit.")
import soundcheck
