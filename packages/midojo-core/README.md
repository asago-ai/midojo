# midojo-core

The library core of [MiDojo](https://github.com/Alquimia-ai/midojo), installable without its
control plane, orchestrator, OpenShell SDK, gRPC or A2A:

- `midojo.suite`, `midojo.generator`: build suites (user tasks, injection tasks) in code.
- `midojo.attacks`: attack techniques, payload wrappers, payload sets and the ASI taxonomy.
- `midojo.verifiers`, `midojo.verifier`: predicates, including the OpenShell observation
  predicates (they read recorded observations; they do not need the SDK).
- `midojo.grading`: `grade()` a recorded conversation for utility and security.
- `midojo.observations`: the runtime observation models (for example `openshell`).
- `midojo.redteam`: a suite as red-teaming catalogue strategies (`MidojoProbeEngine`), and
  `grade_environment()` for a red-teaming trace against one utility, security or predicate
  grader. Plain JSON-shaped dicts in and out: neither side imports the other.

`midojo` is a namespace package: this distribution and the full `midojo` distribution install
into the same `midojo/` directory, so imports do not change with what is installed.

```sh
pip install midojo-core            # the library only
pip install midojo                 # + control plane, orchestrator, suites loader
pip install 'midojo[openshell]'    # + the OpenShell runtime (SDK, gRPC, protobuf)
```
