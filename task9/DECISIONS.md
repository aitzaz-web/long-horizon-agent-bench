# Decisions for task9 (tick-compress), specification stage

1. **The one task not built on an existing open-source repository.** Every
   other task starts from a pinned commit of a real project. Here the point
   is to measure how well an agent finds structure in data it cannot see the
   source of. That requires a data generator the agent never sees, and no
   existing compression library offers a fixed small interface with a
   hidden-data generator. Building it on, say, an open-source tick-data
   package would mostly measure how well the agent reads that package.
   Instead the starting package is deliberately small: a baseline encoder,
   zlib, and the interface. Everything the agent learns about the data comes
   from the sample files.
2. **Synthetic, not real, market data**, so hidden files can be drawn fresh
   from the same distribution with new seeds (no lookahead or overlap
   questions, unlike task4's real series) and nothing licensed is
   redistributed.
3. **Size limit on embedded data** is part of the gate, so that "compression"
   by shipping a large dictionary trained on the samples is not rewarded.
