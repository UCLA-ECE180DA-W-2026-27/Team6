import collections
import queue
import time
import warnings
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
MAX_SPEECH_EXTENSION = 10.0  # Max seconds to wait for speech to finish

# Use "tiny.en" or "base.en" on the 2GB Pi 4; switch to "small.en" on the 8GB Pi 5
MODEL_SIZE = "tiny.en"
VAD_ONNX_PATH = str(Path(__file__).resolve().with_name("silero_vad.onnx"))

# --- Vocabulary Biasing ---
INITIAL_PROMPT = "Commands for a robot dog named Byte. Hey Byte, come here, sit, stay."
HOTWORDS = "Byte"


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


def transcribe_sentences(
    device=None,
    channels=1,
    model_size=MODEL_SIZE,
    vad_onnx_path=VAD_ONNX_PATH,
    silence_duration=SILENCE_DURATION,
    pre_speech_pad=PRE_SPEECH_PAD,
    listen_duration=None,
    max_speech_extension=MAX_SPEECH_EXTENSION,
    initial_prompt=INITIAL_PROMPT,
    hotwords=HOTWORDS,
):
    """Yield each non-empty transcription after VAD detects an utterance boundary.

    The generator listens until it is closed or interrupted. ``device=None``
    uses the system's default input device; set ``channels`` to match that
    device. With a finite ``listen_duration``, it continues while speech is
    active, up to ``max_speech_extension`` seconds, to wait for the utterance
    to finish.
    """
    if listen_duration is not None and listen_duration < 0:
        raise ValueError("listen_duration must be non-negative")
    if max_speech_extension < 0:
        raise ValueError("max_speech_extension must be non-negative")

    audio_queue = queue.Queue()

    def audio_callback(indata, frames, time_info, status):
        if status:
            audio_queue.put(status)

        if indata.ndim == 2 and indata.shape[1] > 1:
            mono = indata.mean(axis=1).astype(np.float32)
        else:
            mono = indata.reshape(-1).astype(np.float32)
        audio_queue.put(mono)

    vad_model = SileroVADOnnx(vad_onnx_path)
    whisper = WhisperModel(
        model_size, device="cpu", compute_type="int8", cpu_threads=4
    )

    pre_buffer_chunks = int((pre_speech_pad * SAMPLE_RATE) / VAD_CHUNK_SAMPLES)
    ring_buffer = collections.deque(maxlen=pre_buffer_chunks)
    silence_chunks_needed = int(
        (silence_duration * SAMPLE_RATE) / VAD_CHUNK_SAMPLES
    )
    speech_buffer = []
    is_speaking = False
    silence_counter = 0

    def transcribe_audio(audio_data):
        segments, _ = whisper.transcribe(
            audio_data,
            beam_size=2,
            language="en",
            vad_filter=False,
            initial_prompt=initial_prompt,
            hotwords=hotwords,
        )
        return " ".join(seg.text.strip() for seg in segments).strip()

    with sd.InputStream(
        device=device,
        samplerate=SAMPLE_RATE,
        blocksize=VAD_CHUNK_SAMPLES,
        channels=channels,
        dtype="float32",
        callback=audio_callback,
    ):
        listen_deadline = (
            None
            if listen_duration is None
            else time.monotonic() + listen_duration
        )
        extension_deadline = None
        while True:
            now = time.monotonic()
            if listen_deadline is None:
                deadline = None
            elif now < listen_deadline:
                deadline = listen_deadline
            elif is_speaking:
                if extension_deadline is None:
                    extension_deadline = listen_deadline + max_speech_extension
                if now >= extension_deadline:
                    break
                deadline = extension_deadline
            else:
                break

            timeout = None if deadline is None else deadline - now
            if timeout is not None and timeout <= 0:
                break

            try:
                chunk = audio_queue.get(timeout=timeout)
            except queue.Empty:
                continue

            if deadline is not None and time.monotonic() >= deadline:
                continue

            if not isinstance(chunk, np.ndarray):
                warnings.warn(str(chunk), RuntimeWarning, stacklevel=2)
                continue

            speech_prob = vad_model(chunk, SAMPLE_RATE)

            if speech_prob >= VAD_THRESHOLD:
                if not is_speaking:
                    is_speaking = True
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

                    text = transcribe_audio(audio_data)
                    if text:
                        yield text
            else:
                ring_buffer.append(chunk)

    if speech_buffer:
        text = transcribe_audio(np.concatenate(speech_buffer))
        if text:
            yield text


def main():
    device_id = find_respeaker()
    print(f"Listening on ReSpeaker (device #{device_id})...")
    try:
        for sentence in transcribe_sentences(device=device_id, channels=2):
            print(f"> {sentence}")
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()