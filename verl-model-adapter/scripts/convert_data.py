"""
VERL Data Format Conversion Helper

Convert datasets to VERL-compatible formats:
- SFT: messages format with role/content pairs
- GRPO: prompt format with reward_model

Example usage:
    python convert_data.py --input data.json --output train.parquet --format sft
    python convert_data.py --input rl_data.json --output train.parquet --format grpo --ground-truth-col answer
"""

import argparse
import json
import pandas as pd
from pathlib import Path


def convert_to_sft_messages(row, prompt_col="prompt", response_col="response", system_msg=None):
    """Convert row to SFT messages format."""
    messages = []
    if system_msg:
        messages.append({"role": "system", "content": system_msg})
    messages.append({"role": "user", "content": row[prompt_col]})
    messages.append({"role": "assistant", "content": row[response_col]})
    return {"messages": messages}


def convert_to_grpo_prompt(row, prompt_col="prompt", ground_truth_col="answer", 
                           data_source="custom", ability="math"):
    """Convert row to GRPO prompt format."""
    return {
        "data_source": data_source,
        "prompt": [{"role": "user", "content": row[prompt_col]}],
        "ability": ability,
        "reward_model": {
            "style": "rule",
            "ground_truth": str(row[ground_truth_col])
        },
        "extra_info": {
            "split": "train",
            "index": row.get("index", 0),
            "question": row[prompt_col],
            "answer": row[ground_truth_col]
        }
    }


def convert_alpaca_to_sft(row):
    """Convert Alpaca format (instruction/input/output) to SFT messages."""
    instruction = row["instruction"]
    if row.get("input"):
        instruction += "\n" + row["input"]
    return {
        "messages": [
            {"role": "user", "content": instruction},
            {"role": "assistant", "content": row["output"]}
        ]
    }


def main():
    parser = argparse.ArgumentParser(description="Convert data to VERL format")
    parser.add_argument("--input", required=True, help="Input data file (JSON/CSV/Parquet)")
    parser.add_argument("--output", required=True, help="Output Parquet file")
    parser.add_argument("--format", choices=["sft", "grpo"], required=True, help="Target format")
    parser.add_argument("--prompt-col", default="prompt", help="Prompt column name")
    parser.add_argument("--response-col", default="response", help="Response column name (SFT)")
    parser.add_argument("--ground-truth-col", default="answer", help="Ground truth column (GRPO)")
    parser.add_argument("--system-msg", help="System message for SFT")
    parser.add_argument("--data-source", default="custom", help="Data source name (GRPO)")
    parser.add_argument("--ability", default="math", help="Ability type (GRPO)")
    parser.add_argument("--alpaca", action="store_true", help="Input is Alpaca format")
    
    args = parser.parse_args()
    
    input_path = Path(args.input)
    output_path = Path(args.output)
    
    if input_path.suffix == ".json":
        df = pd.read_json(input_path)
    elif input_path.suffix == ".csv":
        df = pd.read_csv(input_path)
    elif input_path.suffix == ".parquet":
        df = pd.read_parquet(input_path)
    else:
        raise ValueError(f"Unsupported input format: {input_path.suffix}")
    
    if args.format == "sft":
        if args.alpaca:
            converted = df.apply(convert_alpaca_to_sft, axis=1).tolist()
        else:
            converted = df.apply(
                lambda row: convert_to_sft_messages(
                    row, args.prompt_col, args.response_col, args.system_msg
                ), axis=1
            ).tolist()
    else:  # grpo
        converted = df.apply(
            lambda row: convert_to_grpo_prompt(
                row, args.prompt_col, args.ground_truth_col,
                args.data_source, args.ability
            ), axis=1
        ).tolist()
    
    converted_df = pd.DataFrame(converted)
    converted_df.to_parquet(output_path, index=False)
    
    print(f"Converted {len(converted_df)} samples to {args.format} format")
    print(f"Output saved to: {output_path}")
    
    sample = converted_df.iloc[0]
    print(f"\nSample output:")
    print(json.dumps(sample, indent=2, ensure_ascii=False)[:500])


if __name__ == "__main__":
    main()