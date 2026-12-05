`qa/writingbench.py` reproduces the evaluation prompt (`evaluate_system`, `evaluate_prompt`)
from https://github.com/X-PLUG/WritingBench (`prompt.py`), licensed under the Apache License 2.0:
https://www.apache.org/licenses/LICENSE-2.0

Changes: the prompt text is unchanged; criteria generation is our own prompt following the
paper's method (5 query-specific criteria with 1-10 rubrics); scoring uses an LLM judge
instead of WritingBench's fine-tuned critic model.

Citation: Wu, Y., Mei, J., Yan, M., et al. WritingBench: A Comprehensive Benchmark for
Generative Writing. arXiv:2503.05244 (2025).
