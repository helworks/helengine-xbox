# Original Xbox guest observations

Run `python -B test_witness.py` in this directory. These tests build synthetic
images and use xemu responses in memory. They never start an emulator.

## Mapping a symbol

Use the three files from one link in the same directory. For each variant,
`function(path_to_default_xbe, MENU)` compares the Xbox executable section
with the x86 PE32 `.text` bytes in `main.exe`. The section virtual address must
match the preferred PE image base plus the section RVA. The helper checks
each applicable `main.map` offset against that address. It rejects missing
or ambiguous symbols. A map supplies entry addresses, so the returned span
includes padding up to the next distinct mapped address. Use `SCENE` for
HarnessSceneComponent::Update and `PRESENT` for its PresentCode method.

## Capturing a hit

While frozen, arm `w.arm('menu', *function(path, MENU))` or its scene
equivalent. Apply one input and call `w.step()` for that frame. A debugger
stop with zero frames completed must yield a single execution event. The
collector checks its ID, virtual address, EIP and registers against
`get_state`. It compares the entire linked span to virtual memory before
calling `on_hit(phase, registers)`, clearing the breakpoint and finishing
the interrupted frame. Call `w.close()` at each phase deadline.

Use the xemu bridge's `cpu` view with `read_memory` for all pointers and
instructions. The `main` window in `read_memory_batch` addresses physical
RAM. All journal addresses from this helper are absolute virtual addresses.

## State and HUD

At each update entry, ECX points to the IUpdateable subobject. Subtract
`UPDATE_INTERFACE` once to recover the complete component. Pass that address
to `w.state_address`, `w.replay`, `w.hud` and `w.result`.

`w.replay(component)` follows StateValue and reads 36 contiguous bytes from
Tick through Digest. It returns the address, original bytes and a dictionary
with tick, held, seen, released and digest. The three button masks are
little-endian unsigned 64-bit values.

`w.hud(component)` follows HeldText and SeenText. The managed string uses
the 32-bit libc++ representation. An even first byte encodes twice the
length of inline text. An odd first byte selects separate storage with
length at +4 and pointer at +8. The null flag follows the 12-byte string.
`w.result(component)` returns the character address and exact bytes including
the trailing zero. Compare the displayed decimal number with the observed
tick times the variant's gain plus revision 1.

The linked getters locate OwnerCore at +8, TotalElapsedSeconds at +352,
Scenario at +40 and StateValue at +68. The state fields begin at +8, +16,
+24, +32 and +40 respectively. The four bytes following Tick are padding.
HeldText and SeenText are at +80 and +84. Each TextComponent stores its
managed string at +64.

In the reviewed pair, PresentCode loads StateValue and Tick at +0x18 and
computes the result with a single LEA. Its scale byte at +0x20 changes
from 0x49 to 0x89. The two calculations are tick + 2 × tick + 1 and
tick + 4 × tick + 1. The collector checks the whole mapped span in memory
and the gain encoded by that instruction.

## Recording

Use `runtime/record.py NAME --probe` in the private Xbox launcher. The
optional `--window FIRST LAST` bounds the absolute steps seeking the menu.
`--scene FIRST LAST` controls the scene breakpoint and recording endpoint
relative to the menu hit. Each `--press a:5:9` supplies one inclusive input
interval. A probe can request selected frames with `--sample 1 4 25 90`.
It also captures each change of the elapsed counter and the final frame.
With `--retry a:5:54,a:85:134` a private probe saves the first completed
menu frame, tries the primary inputs, and restores that point in the same
generation if the first route misses the scene. Each additional retry has
its own button schedule and PNG prefix. The proof path disables this option.
Run without probe options for the fixed four-boot proof. The private
journal starts at launch. The public timeline starts at the menu hit,
with its first guest image after the interrupted step completes.

## Reviewed timing and presentation

The private boot advances in contiguous runs of at most 300 frames.
The menu breakpoint is armed for step 1685. It hits at absolute frame
1694, and the 436 published images cover frames 1695 through 2130.
Button A is down on relative steps 7–40 and 80–118. The scene breakpoint
is armed for relative step 80. The menu clock is sampled at steps 1 and 18.

The screenshot shows the frame that the GPU has presented. The memory
read checks the string already prepared by the CPU. In the A timing probe,
relative image 436 displayed tick 95 and result 286 while RAM held tick 97.
The CPU result for tick 97 is 292 in A and 486 in B. Keep both observations
at their recorded times. The final image can lag the CPU by two updates.
