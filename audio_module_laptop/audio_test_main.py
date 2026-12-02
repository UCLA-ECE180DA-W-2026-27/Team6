from whisper_audio2txt import find_laptop_mic, transcribe_sentences

LISTEN_DURATION_SECONDS = 3
MAX_SPEECH_EXTENSION_SECONDS = 10


def main():
    device_id = find_laptop_mic()
    print(
        f"Preparing to listen for {LISTEN_DURATION_SECONDS} seconds "
        "(model startup may take a moment)..."
    )
    while True:
        print(
            f"Listening for {LISTEN_DURATION_SECONDS} seconds "
            f"(up to {MAX_SPEECH_EXTENSION_SECONDS} more if speech is active)..."
        )
        try:
            sentences = list(
                transcribe_sentences(
                    device=device_id,
                    listen_duration=LISTEN_DURATION_SECONDS,
                    max_speech_extension=MAX_SPEECH_EXTENSION_SECONDS,
                )
            )
        except KeyboardInterrupt:
            print("\nStopped before the listening window ended.")
            return

        if sentences:
            print("Transcriptions:")
            for sentence in sentences:
                print(f"> {sentence}", flush=True)
        else:
            print("No speech detected.")


if __name__ == "__main__":
    main()
