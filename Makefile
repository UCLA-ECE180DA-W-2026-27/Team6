AUDIO_DIR := audio_module
AUDIO_ARCHIVE := $(AUDIO_DIR)/audio_assets.zip
WAV_FILES := $(wildcard $(AUDIO_DIR)/*.wav)

.DEFAULT_GOAL := unzip
.PHONY: zip unzip

zip:
	@if [ -z "$(WAV_FILES)" ]; then \
		echo "No WAV files found in $(AUDIO_DIR)/" >&2; \
		exit 1; \
	fi
	zip -j -FS "$(AUDIO_ARCHIVE)" $(WAV_FILES)

unzip:
	@if [ ! -f "$(AUDIO_ARCHIVE)" ]; then \
		echo "Missing $(AUDIO_ARCHIVE); run 'make zip' where the WAV files are available." >&2; \
		exit 1; \
	fi
	unzip -n "$(AUDIO_ARCHIVE)" -d "$(AUDIO_DIR)"
