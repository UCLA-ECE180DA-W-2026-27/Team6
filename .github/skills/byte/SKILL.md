---
name: byte
description: Shared project context and engineering guidance for Byte, the local-first robotic pet companion.
---

# Byte Project Skill

Use this skill when implementing, reviewing, testing, or documenting Byte software or hardware integrations.

## Project context

Byte is a low-cost, open-source robotic pet built by a four-person UCLA ECE student team. The current targets are approximately $140 BOM, $200 retail, and 1–2 hours of runtime. Byte is intended to teach children responsibility through low-stakes pet ownership and provide hobbyists with an extensible platform whose behavior and personality can be customized.

All AI and sensory processing should run locally. The companion app may communicate with the Pi over its local Wi-Fi network; do not introduce cloud services, remote telemetry, or external data transmission unless the team explicitly changes this requirement.

### Separate implemented behavior from project plans

The project description includes both current design targets and future features. Inspect the repository and confirm hardware tests before describing a feature or device as implemented, supported, or verified. The current repository is primarily an audio module; do not assume the full state machine, vision pipeline, companion app, or care mechanics already exist.

## Design principles

- **Local-first and privacy-conscious:** Keep inference and user data on-device. Avoid retaining raw audio or images unless a feature requires it; explain retention and consent implications when proposing persistent user data.
- **Modular and fault-tolerant:** Isolate sensing, decision, and action modules. A failed camera should not crash speech processing. Recover when safe; otherwise transition to a safe state.
- **Resource-aware:** Target a Raspberry Pi 5 with 8 GB RAM. Account for memory, CPU, startup time, latency, thermal load, and power use before adding dependencies or models.
- **Safe actuation:** Keep motor, servo, and other hardware commands behind deterministic, validated interfaces. Manual overrides can bypass LLM decisions, but must not bypass hardware safety interlocks.
- **Explain consequential tradeoffs:** For significant design choices, state assumptions and the relevant benefits, costs, and risks. Avoid listing trivial pros and cons for routine edits.

## Top-level state machine

The intended coordinator has four states:

1. **SENSING (default):** Collect processed, high-level input events over a short sampling interval. If inputs conflict, use the latest event.
2. **DECISION:** Give the local LLM sensor context, user ID, mood, and relationship score (0–100). The LLM selects one or more predefined actions. A manual override from the companion app bypasses this decision step.
3. **ACTION:** Execute selected behavior through motors, displays, speakers, or other outputs. Pause new sensor polling until active modules report completion.
4. **ERROR:** Isolate module failures and recover where possible. If recovery is unsafe, use a safe shutdown or other explicitly defined safe behavior.

Keep transitions and module contracts explicit. Handle timeouts, cancellation, stale events, and failed completion reports so an action cannot block the rest of the system indefinitely.

## Hardware reference

These are project targets, not proof of compatibility. Verify interfaces, power, drivers, and physical constraints before relying on them.

- **Compute:** Raspberry Pi 5, 8 GB RAM, quad-core Cortex-A76.
- **Drivetrain:** Differential tank drive for turns and zero-radius spins. A tail servo is a stretch goal.
- **Vision:** Arducam 5 MP OV5647; target 1080p at 30 fps, fixed focus at 1 m or farther.
- **Audio:** Keyestudio ReSpeaker 2-Mic Pi HAT with WM8960 codec, two microphones, three RGB LEDs, 3.5 mm jack, and XH2.54 speaker header. Verify Pi 5 driver compatibility; a USB microphone/speaker is the fallback.
- **Sensors:** BerryIMUv3 (accelerometer, gyroscope, magnetometer, barometer) and an IR sensor for obstacle/surroundings awareness.
- **Displays:** Two SPI screens: one for animated eyes/facial expressions and one for stats and menus. Check for SPI bus contention with ReSpeaker LEDs.
- **Power:** Four AA NiMH rechargeable batteries (4.8 V, 2,000 mAh) are planned for motors; an H'Maston YD42 power bank (5 V, 4.5 A, 10,000 mAh) is planned for logic and peripherals. Verify actual current draw, regulator behavior, and runtime.

## Local AI and I/O pipeline

- **LLM:** Qwen2.5-0.5B, 4-bit quantized (approximately 398 MB), served locally through Ollama. Its small size requires tightly constrained prompts.
- **LLM contract:** Prefer intent classification (for example compliment, insult, or command) and a small set of predefined action tokens. Parse and validate output against an allowlist; malformed, unknown, or delayed output must not trigger arbitrary actions.
- **Speech-to-text:** Offline Vosk with `vosk-model-small-en-us-0.15` (approximately 40 MB) is the baseline. Faster-Whisper with Silero VAD is an option when its accuracy/performance tradeoff is suitable on the Pi 5. The current audio module exposes `transcribe_sentences()` and yields non-empty, VAD-delimited transcriptions.
- **Vision:** OpenCV for emotion detection and color tracking (including ball/battery “food” props); MediaPipe for face detection and owner recognition.
- **Companion app:** A lightweight web server on the Pi's local Wi-Fi network for live stats, manual actions/overrides, and user-edited personality/behavior files. Validate configuration before applying it and reject malformed or unsupported values.

Keep sensor and model outputs as data, not commands. The LLM must never directly control hardware or invent new actions.

## Behavior and user state

- Maintain a relationship score from 0 to 100 per recognized user. New users start wary; petting, compliments, and timely feeding may increase trust. Insults, neglect, and picking Byte up while trust is low may reduce it.
- Unlock `spin`, `sit`, and `bark` only above configured relationship thresholds. `fetch` using a nose magnet is a stretch goal.
- Hunger and rest decay over time. Placing battery props in front of the camera feeds Byte. Care stats should affect posture, eye animations, and responsiveness.
- Support hand-following through palm detection and use BerryIMUv3 data to classify petting, pickup, and tilt interactions.
- Keep relationship data local and associate it with the correct recognized user. Do not silently reset or merge user state.

## Implementation and review checklist

Before changing a module:

1. Inspect its actual code, call sites, dependencies, and tests; do not infer implementation from this project brief.
2. Preserve established interfaces and isolate changes to the requested behavior.
3. Validate external input, model output, and user-edited configuration. Surface failures clearly and keep safe behavior deterministic.
4. Consider timing and real-time effects: blocking work, queue growth, stale sensor data, concurrent callbacks, and cleanup when a stream or action stops.
5. Test normal behavior and relevant failure paths. Prefer mocked sensors/models for deterministic tests; separately identify anything requiring physical hardware validation.
6. Report what changed, what was tested, and any unverified hardware assumptions.

When modifying the audio module, preserve the `transcribe_sentences()` generator contract unless the task explicitly changes it. Its finite `listen_duration` can continue through active speech until VAD detects silence, bounded by `max_speech_extension`.
