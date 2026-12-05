An independent coding agent implemented this task once per requirement, each time from the
instruction with that one requirement deleted. It still passed every test of each requirement
listed under "Requirements the agent met without being told them": the introduction, an example
or another requirement already says what that requirement says, so deleting it removes nothing.

Rewrite the instruction so that each fact is stated once, in the requirement that owns it:

- The introduction says what the change is for and which API it touches. It does not say how
  any requirement behaves.
- A requirement may name a parameter, method or value that another requirement introduces, but
  it does not repeat, summarise or imply how that other requirement behaves.
- An example illustrates only the requirement it sits in.
- Where deleting one requirement also failed tests of another, the other needs a fact that only
  the deleted one states: move that fact to the requirement that owns it.

Keep every requirement, with the same id and tag (`- **R<n> (<TAG>).**`), in the same order.
Keep every behaviour the instruction specifies now: move a fact, never drop it, so that the whole
instruction still says everything an implementation needs. Do not describe the tests and do not
include code longer than three lines.

Reply with the whole instruction.md only.

## Instruction
{instruction}

## Requirements the agent met without being told them
{unneeded}

## Requirements whose deletion also failed tests of other requirements
{collateral}
