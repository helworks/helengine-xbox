MODE := Authored
CONFIGURATION := Debug
SOURCE_ROOT := $(CURDIR)
NATIVE_OBJECT_ROOT := $(CURDIR)/build
GENERATED_CORE_ROOT := $(CURDIR)/generated
CONTENT_ROOT := $(CURDIR)/content
OUTPUT_DIR := $(CURDIR)/disc
override GENERATED_CORE_UNITY := $(CURDIR)/engine.cpp
include Makefile

# Preserve symbol addresses in the PE and map without embedding DWARF in the XBE.
override NXDK_CXXFLAGS := $(filter-out -g -gdwarf-4,$(NXDK_CXXFLAGS)) -include $(CURDIR)/decimal.hpp
override NXDK_LDFLAGS := $(filter-out -debug,$(NXDK_LDFLAGS)) -timestamp:1704067200 -opt:noref
FIXED := $(OBJS) $(AUTHORED_OBJECTS)
.PHONY: fixed
fixed: $(FIXED)
	@printf '%s\n' $(patsubst $(CURDIR)/%,%,$(FIXED)) > build/objects.txt
	@! grep -E 'generated/(HarnessSceneComponent|HarnessState)\.(cpp|hpp)' $(DEPS) $(addsuffix .d,$(AUTHORED_OBJECTS))
	@tar cf /slot/fixed.tar build/objects.txt $$(cat build/objects.txt) build/generated-shaders
