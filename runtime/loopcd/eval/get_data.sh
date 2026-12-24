#!/bin/zsh
# Download the public eval sets (not redistributed here): SimpleQA (OpenAI simple-evals) and HumanEval (OpenAI).
set -euo pipefail
D=${0:A:h}/data; mkdir -p $D
curl -sfL https://openaipublic.blob.core.windows.net/simple-evals/simple_qa_test_set.csv -o $D/simple_qa_test_set.csv
curl -sfL https://github.com/openai/human-eval/raw/master/data/HumanEval.jsonl.gz -o $D/HumanEval.jsonl.gz
wc -l $D/simple_qa_test_set.csv; ls -la $D
