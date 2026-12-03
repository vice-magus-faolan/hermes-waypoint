# Attribution and scope

This is a selected-primitives derivative of [t4lus-sec/pwn-board](https://github.com/t4lus-sec/pwn-board), pinned to `7896f5e853ffca04dfd5f97a5b6a7a80eafee120`, under the MIT notice retained verbatim in LICENSE.

`board_store.py` adapts its bounded text/name validation, fresh per-operation SQLite connections, explicit `BEGIN IMMEDIATE` transactions with rollback, and board-local knowledge/reservation concepts. The schema and mission relationship/fencing rules are specialized here. This is not the complete upstream plugin or a compatibility layer for its databases.

Extraction was selected instead of an extension: upstream registration imports delivery flow/hooks and constructs poller/verifier machinery, while its 1,619-line store has database-global evidence. Retaining that machinery to disable most of it would make an opt-in knowledge-only tool harder to maintain. This derivative omits automatic capture, standing prompt hooks, delivery automation and generic review entirely.

The fact–intent–hint blackboard model is conceptually inspired by [oritera/Cairn](https://github.com/oritera/Cairn). No Cairn AGPL source is included. The unrelated Cairn-Machines project is not this attribution's subject.

Maintainer: `jabez007`. Source approval, native plugin compatibility, model trials and production adoption are separate decisions.
