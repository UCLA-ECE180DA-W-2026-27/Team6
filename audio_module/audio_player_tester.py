from pathlib import Path

from audio_player import find_respeaker_output, play_audio


def main():
    clips = sorted(Path(__file__).resolve().parent.glob("*.wav"))
    if not clips:
        raise FileNotFoundError("No WAV clips found in the audio_module directory")

    device_id = find_respeaker_output()
    while True:
        print("Available WAV clips:")
        for index, clip in enumerate(clips):
            print(f"  {index}: {clip.name}")

        selection = input("Enter a clip number to play, or q to quit: ").strip().lower()
        if selection in ("q", "quit"):
            break
        if not selection.isdigit() or int(selection) >= len(clips):
            print(f"Choose a number from 0 to {len(clips) - 1}, or q to quit.")
            continue

        clip = clips[int(selection)]
        print(f"Playing '{clip.name}' on ReSpeaker (device #{device_id})...")
        result = play_audio(clip, device_id=device_id)
        if result != 0:
            raise RuntimeError(f"Playback failed for '{clip.name}': {result}")
    print("Audio tester stopped.")


if __name__ == "__main__":
    main()
