<!-- ---
!-- Timestamp: 2026-06-22 10:20:51
!-- Author: ywatanabe
!-- File: /home/ywatanabe/proj/paper-scitex-clew/docs/SETUP_SOC.md
!-- --- -->

# Generalized Prompts for Solvers

In this research project, our aim is to test these hypotheses:

1. Scitexification, translation of existing scientific analysis to scitex-way, enables for verification chains in a readable manner
   - minimal
   - verb-forms nodes

2. Scitexification enhance AI Scientist

To clarify these points, we need fair and clear preparation of dataset, execution environment, and prompts (harness) across scitex/plain arms, three cohorts. Here, separation of concern is important.

Dataset preparation must be done in `scitex-dataset`. This enables standardization of dataset in a reusable and testable manner, ensuring no leakage risks.

Prompts, or harness preparation, must be fair. We must separate:

1. Prompts for tasks
2. Prompts for both scitex/plain arms (shared)
2. Prompts for scitexification
3. Prompts for dataset

---

Details are below:

## Dataset Preparation

`scitex-dataset`

## Harness Preparation

### Prompt
### Hooks

<!-- EOF -->