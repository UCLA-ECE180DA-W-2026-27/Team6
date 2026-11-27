import collections
import queue
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort
import sounddevice as sd
from faster_whisper import WhisperModel

# --- Configuration ---
SAMPLE_RATE = 16000
VAD_CHUNK_SAMPLES = 512  # Silero VAD requires 512 samples at 16kHz (32ms)
VAD_THRESHOLD = 0.5      # Speech probability threshold (0.0 - 1.0)
SILENCE_DURATION = 0.8   # Seconds of silence before transcribing
PRE_SPEECH_PAD = 0.3     # Seconds of audio to keep before speech triggers

# Use "tiny.en" or "base.en" on the 2GB Pi 4; switch to "small.en" on the 8GB Pi 5
MODEL_SIZE = "tiny.en"
VAD_ONNX_PATH = str(Path(__file__).resolve().with_name("silero_vad.onnx"))

# --- Vocabulary Biasing ---
INITIAL_PROMPT = "Commands for a robot dog named Byte. Hey Byte, come here, sit, stay."
HOTWORDS = "Byte"

audio_queue = queue.Queue()


class SileroVADOnnx:
    """Lightweight ONNX wrapper for Silero VAD v5/v6 (no PyTorch dependency)."""

    def __init__(self, model_path):
        opts = ort.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        self.session = ort.InferenceSession(
            model_path, sess_options=opts, providers=["CPUExecutionProvider"]
        )
        self.reset_states()

    def reset_states(self):
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, 64), dtype=np.float32)

    def __call__(self, chunk, sample_rate=16000):
        # Silero v5+ expects 64 context samples prepended to the 512-sample chunk
        x = np.reshape(chunk, (1, -1)).astype(np.float32)
        x = np.concatenate([self._context, x], axis=1)
        self._context = x[:, -64:]

        ort_inputs = {
            "input": x,
            "state": self._state,
            "sr": np.array(sample_rate, dtype=np.int64),
        }
        out, self._state = self.session.run(None, ort_inputs)
        return float(out[0][0])


def find_respeaker():
    for idx, dev in enumerate(sd.query_devices()):
        name = dev["name"].lower()
        if ("seeed" in name or "wm8960" in name) and dev["max_input_channels"] >= 2:
            return idx
    raise RuntimeError("ReSpeaker HAT not found. Check 'arecord -l'.")


def audio_callback(indata, frames, time_info, status):
    if status:
        print(status, flush=True)

    if indata.ndim == 2 and indata.shape[1] > 1:
        mono = indata.mean(axis=1).astype(np.float32)
    else:
        mono = indata.reshape(-1).astype(np.float32)

    audio_queue.put(mono)


def main():
    device_id = find_respeaker()

    print("Loading Silero VAD (ONNX)...")
    vad_model = SileroVADOnnx(VAD_ONNX_PATH)

    print(f"Loading Faster-Whisper ({MODEL_SIZE})...")
    whisper = WhisperModel(MODEL_SIZE, device="cpu", compute_type="int8", cpu_threads=4)

    pre_buffer_chunks = int((PRE_SPEECH_PAD * SAMPLE_RATE) / VAD_CHUNK_SAMPLES)
    ring_buffer = collections.deque(maxlen=pre_buffer_chunks)

    silence_chunks_needed = int((SILENCE_DURATION * SAMPLE_RATE) / VAD_CHUNK_SAMPLES)
    speech_buffer = []
    is_speaking = False
    silence_counter = 0

    print(f"\nListening on ReSpeaker (device #{device_id})...\n")

    try:
        with sd.InputStream(
            device=device_id,
            samplerate=SAMPLE_RATE,
            blocksize=VAD_CHUNK_SAMPLES,
            channels=2,
            dtype="float32",
            callback=audio_callback,
        ):
            while True:
                chunk = audio_queue.get()
                speech_prob = vad_model(chunk, SAMPLE_RATE)

                if speech_prob >= VAD_THRESHOLD:
                    if not is_speaking:
                        is_speaking = True
                        print("\r... listening", end="", flush=True)
                        speech_buffer.extend(ring_buffer)
                        ring_buffer.clear()

                    speech_buffer.append(chunk)
                    silence_counter = 0

                elif is_speaking:
                    speech_buffer.append(chunk)
                    silence_counter += 1

                    if silence_counter >= silence_chunks_needed:
                        audio_data = np.concatenate(speech_buffer)
                        speech_buffer.clear()
                        is_speaking = False
                        silence_counter = 0
                        vad_model.reset_states()

                        print("\r... transcribing", end="", flush=True)
                        start_t = time.time()

                        segments, _ = whisper.transcribe(
                            audio_data,
                            beam_size=2,
                            language="en",
                            vad_filter=False,
                            initial_prompt=INITIAL_PROMPT,
                            hotwords=HOTWORDS,
                        )
                        text = " ".join(seg.text.strip() for seg in segments).strip()
                        elapsed = time.time() - start_t

                        if text:
                            print(f"\r> {text}  ({elapsed:.2f}s)")
                        else:
                            print("\r" + " " * 30 + "\r", end="", flush=True)
                else:
                    ring_buffer.append(chunk)

    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()