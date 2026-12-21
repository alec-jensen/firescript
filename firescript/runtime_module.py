"""The compiled runtime (std/internal/*.fire) as a lazily materialized FIR module.

A program uses only a small part of the runtime: a typical compile lowers a
few dozen of its ~160 functions. Each runtime function is therefore kept as
its own pickled blob and only turned back into a FIRFunction when lowering
first asks for it by name, instead of unpickling the whole module (about a
megabyte) on every compile.

The same object is used whether the runtime was just compiled or came from
the on-disk build cache (see build_cache.py), so both paths hand lowering
identical function objects.
"""

import pickle


class RuntimeFIRModule:
    """Stands in for the runtime's FIRModule; functions load on first use."""

    def __init__(self, name, types, constants, global_vars, function_names, function_blobs):
        self.name = name
        self.types = types
        self.constants = constants
        self.global_vars = global_vars
        # Parallel lists, in the module's original function order.
        self._function_names = function_names
        self._function_blobs = function_blobs
        # First definition wins, as with dict.setdefault over the function list.
        self._index = {}
        for index, function_name in enumerate(function_names):
            self._index.setdefault(function_name, index)
        self._loaded = {}  # index -> FIRFunction

    @classmethod
    def from_fir_module(cls, module) -> "RuntimeFIRModule":
        return cls(
            module.name,
            module.types,
            module.constants,
            module.global_vars,
            [function.name for function in module.functions],
            [pickle.dumps(function, protocol=pickle.HIGHEST_PROTOCOL) for function in module.functions],
        )

    def _load(self, index):
        function = self._loaded.get(index)
        if function is None:
            function = self._loaded[index] = pickle.loads(self._function_blobs[index])
        return function

    def has_function(self, name) -> bool:
        return name in self._index

    def function(self, name):
        """The runtime function called `name`, or None."""
        index = self._index.get(name)
        return None if index is None else self._load(index)

    @property
    def functions(self) -> list:
        """Every function, in order (materializes them all)."""
        return [self._load(index) for index in range(len(self._function_names))]

    # Only the picklable description is persisted, never the loaded functions.
    def __reduce__(self):
        return (
            RuntimeFIRModule,
            (self.name, self.types, self.constants, self.global_vars,
             self._function_names, self._function_blobs),
        )
