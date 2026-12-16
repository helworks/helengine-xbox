include fixed.mk

# Session startup creates one Clang PCH. Only immutable header dependencies enter it.
.PHONY: warm edit build/gameplay.obj
warm:
	$(CXX) $(NXDK_CXXFLAGS) $(GENERATED_CORE_CXXFLAGS) -MMD -MF prefix.d -x c++-header prefix.hpp -o prefix.pch
	! grep -E '(generated|game)/(HarnessSceneComponent|HarnessState)\.(cpp|hpp)' prefix.d
ifneq ($(wildcard probe.cpp),)
	$(CXX) $(NXDK_CXXFLAGS) $(CXXFLAGS) -c probe.cpp -o build/probe.obj
endif

extra := $(if $(wildcard probe.cpp),build/probe.obj)
stamp = @awk '{print $$1}' /proc/uptime >> phases

build/gameplay.obj:
	@: > phases
	$(stamp)
	$(CXX) $(GENERATED_CORE_CXXFLAGS) -include-pch prefix.pch -c gameplay.cpp -o $@
	$(stamp)

# Keep nxdk's complete ordered library and object dependency list.
main.exe: build/gameplay.obj $(extra)

edit: main.exe
	$(stamp)
	$(CXBE) -OUT:default.xbe -TITLE:$(XBE_TITLE) main.exe
	$(stamp)
