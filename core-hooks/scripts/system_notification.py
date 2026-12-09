#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.8"
# dependencies = [
#   "chime",
# ]
# ///

import sys
import platform
import glob as globmod


def has_audio_output():
    """Check if the system has audio output devices available."""
    system = platform.system()
    if system == "Darwin":
        return True
    if system == "Linux":
        # Check for PCM playback devices in /dev/snd/
        return len(globmod.glob("/dev/snd/pcm*p*")) > 0
    # Unknown platform, assume audio is available
    return True


# The sound flags in their order of precedence, each with the chime function
# that plays it.
SOUNDS = (("success", "success"), ("error", "error"), ("info", "info"), ("attention", "warning"))


def play_notification_sound(sound_type="default"):
    """Play the chime sound of `sound_type` with the material theme. A type
    that SOUNDS does not list plays the warning sound."""
    if not has_audio_output():
        return

    try:
        import chime

        chime.theme('material')
        # sync=True avoids hanging.
        getattr(chime, dict(SOUNDS).get(sound_type, "warning"))(sync=True)
    except Exception:
        pass  # Silent failure — no audio fallback


def main():
    try:
        for flag, _ in SOUNDS:
            if f"--{flag}" in sys.argv[1:]:
                play_notification_sound(flag)
                break
    except Exception:
        pass
    sys.exit(0)


if __name__ == '__main__':
    main()
