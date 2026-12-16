# Keep the SDK link order and timestamps while omitting the large symbol map.
include full.mk
override LDFLAGS := $(filter-out -map:%,$(LDFLAGS))
