"""
Microphone -> sentences, using the team's audio_module (Silero VAD + Faster-Whisper), unchanged.
Runs in its own thread; if the mic or the models fail, Byte keeps running without voice.
"""
import re
import threading
import time

VOICE_MODEL = "tiny.en"   # "base.en" is more accurate but slower (CPU is shared with vision + Ollama)
MIC_DEVICE = None         # None = auto (ReSpeaker, else any mic). Or a number from:  python3 voice.py --list

# Whisper sometimes "hears" Byte's own barks or noise as these
_NOISE = re.compile(r"^\W*((woof|bark|arf|ruff|grr+|ow+|huh|hmm+|uh+|um+)\W*)+$|^\s*[\[\(].*[\]\)]\s*$", re.I)


def pick_mic():
    """Returns (device index, channels) or (None, None) if there's no microphone at all."""
    import sounddevice as sd
    devs = list(enumerate(sd.query_devices()))
    inputs = [(i, d) for i, d in devs if d["max_input_channels"] > 0]
    if MIC_DEVICE is not None:
        d = sd.query_devices(MIC_DEVICE)
        return MIC_DEVICE, min(2, d["max_input_channels"])
    for i, d in inputs:                                   # 1) the ReSpeaker HAT
        n = d["name"].lower()
        if ("seeed" in n or "wm8960" in n) and d["max_input_channels"] >= 2:
            return i, 2
    for i, d in inputs:                                   # 2) a USB microphone / webcam mic
        if "usb" in d["name"].lower():
            return i, 1
    try:                                                  # 3) the system default, if it is a real input
        di = sd.default.device[0]
        if di is not None and di >= 0 and sd.query_devices(di)["max_input_channels"] > 0:
            return di, 1
    except Exception:
        pass
    if inputs:                                            # 4) anything that can record
        return inputs[0][0], 1
    return None, None


class VoiceListener(threading.Thread):
    def __init__(self, on_text, is_muted=lambda: False):
        super().__init__(daemon=True)
        self.on_text = on_text
        self.is_muted = is_muted
        self.running = True
        self.ok = False
        self.state = "starting"

    def run(self):
        try:
            from audio_module.whisper_audio2txt import transcribe_sentences
            dev, ch = pick_mic()
        except Exception as e:
            self.state = "off"
            print(f"[voice] off ({e}). Install: pip install faster-whisper onnxruntime sounddevice")
            return
        if dev is None:
            self.state = "no mic"
            print("[voice] off: no microphone found (check 'arecord -l'). Byte keeps running without voice.")
            return
        import sounddevice as sd
        print(f"[voice] listening on device #{dev}: {sd.query_devices(dev)['name']} ({ch} ch)")
        delay, last_err = 3.0, ""
        while self.running:
            try:
                self.ok, self.state = True, "listening"
                for text in transcribe_sentences(device=dev, channels=ch, model_size=VOICE_MODEL):
                    delay = 3.0
                    if not self.running:
                        break
                    if self.is_muted():
                        print(f"[voice] (ignored while barking: \"{text}\")")
                        continue
                    if _NOISE.match(text):
                        continue
                    self.on_text(text)
            except Exception as e:
                self.ok, self.state = False, "error"
                if str(e) != last_err:                    # don't spam the same error
                    print(f"[voice] error ({e}); will keep retrying quietly")
                    last_err = str(e)
                time.sleep(delay)
                delay = min(delay * 2, 60.0)

    def stop(self):
        self.running = False


if __name__ == "__main__":
    # python3 voice.py --list   -> show audio devices
    # python3 voice.py          -> print what it hears
    import sys
    import sounddevice as sd
    if "--list" in sys.argv:
        print(sd.query_devices())
        print("\nPicked:", pick_mic())
    else:
        L = VoiceListener(lambda t: print(f"heard: {t}"))
        L.start()
        try:
            while L.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
