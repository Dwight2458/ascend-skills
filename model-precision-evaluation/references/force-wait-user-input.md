# Force Wait For User Input

In automated modes such as `--permission-mode dontAsk`, interactive question tools such as `AskUserQuestion` or `request_user_input` may be auto-approved and return empty answers. **Use this file only after the active workflow step has already entered a step-defined user-wait state.** At that point, the reliable way to force the pause is: **for the current turn, output plain text only and call no tools**.

## Rules

1. **These rules apply only to an already-triggered waiting turn**: do not use them to avoid remaining in-step work such as required official search, tool search, installation, repair, fallback, launch, supervision, or gap analysis.
2. **The waiting step owns the entire turn**: output plain text only, call no tools, and end the turn immediately after the message.
3. **Wait for a new user message**: never assume a choice or skip the step by applying defaults yourself.
4. **Ask again when the reply is incomplete**: if any required field is missing, prompt again in another plain-text-only, no-tools turn.
5. **Escape hatch**: skip the waiting step only when it exists solely to collect missing required information and the triggering user message already provides all required fields. Do not use this escape hatch when explicit user confirmation or selection is required.
6. **Dataset or tool selection waits belong to Step 4**: when the wait is for choosing or confirming datasets, tools, or other pre-launch execution settings, do not stop in Step 2 or Step 3 for that choice. Let Step 2 and Step 3 finish their required work first, then use the Step 4 structured confirmation screen.

Each calling site must make clear what the user needs to provide next. When a structured waiting screen exists, it should define what to display, required fields, optional fields, defaults, and example replies.
