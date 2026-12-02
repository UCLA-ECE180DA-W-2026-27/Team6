from audio_player import CLIPS, ensure_clips, find_laptop_output, play_audio


def main():
    ensure_clips()
    clips = sorted(CLIPS)
    device_id = find_laptop_output()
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
        print(f"Playing '{clip.name}' on laptop speaker (device #{device_id})...")
        result = play_audio(clip, device_id=device_id)
        if result != 0:
            raise RuntimeError(f"Playback failed for '{clip.name}': {result}")
    print("Audio tester stopped.")


if __name__ == "__main__":
    main()
