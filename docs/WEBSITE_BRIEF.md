# LLM-Tron website brief

Build a polished, static website for **LLM-Tron**, an open-source, self-hosted workspace for preparing data, fine-tuning language models, evaluating results, and using trained models.

The repository is <https://github.com/nelsondev/llm-tron>. Read the root `README.md`, `docs/README.md`, and `docs/WORKER.md` before writing copy or installation instructions. Treat those files and the current application as the source of truth.

## Goal

Make it immediately clear what LLM-Tron does, why someone would use it, and how to get started. The key differentiator is its separation of the interface and GPU worker: host the interface somewhere convenient and connect a worker running on another machine or a cloud GPU VM.

The site should feel like a real open-source product website: concise, welcoming, technically accurate, and easy to navigate.

## Design direction

Match LLM-Tron's visual identity without copying the application screen wholesale:

- Dark, understated surfaces with its distinctive green accent and restrained cyber-blue highlights.
- Crisp borders, thoughtful spacing, compact controls, and subtle motion.
- Clear typography and an intentional hierarchy; avoid oversized marketing cards and excessive gradients.
- Responsive and accessible, including keyboard navigation and reduced-motion support.
- Make the application itself the visual centerpiece.

## Content and structure

Create a cohesive site with:

1. **Hero:** A direct headline and short explanation of the app and remote-worker architecture. Include clear links to GitHub and installation instructions.
2. **Product previews:** Show what the actual interface looks like—ideally the project workspace, training results, validator graph, and chat. Use real screenshots if you can capture them from a local or demo instance with safe sample data. If screenshots aren't available, create clearly labeled representative previews; don't present invented interface details as screenshots.
3. **Features:** Briefly explain the workflow: projects and JSONL examples, dataset versions, LoRA training and automatic tuning, evaluation and visual validators, chat, and model export.
4. **Architecture:** A simple visual showing the web app and an outward-connecting GPU worker, with the worker able to run on another machine.
5. **Quick start:** Give a copyable Docker-based setup for the web app and NVIDIA worker, including pairing. Use the current repository instructions rather than inventing commands. Explain that the worker needs a reachable app address and that the published worker image targets NVIDIA/CUDA.
6. **Documentation:** Provide an easy-to-scan documentation landing area with links to the deployment, worker, and implementation guides. Explain the main workflow in plain language.
7. **Footer:** Link to the GitHub repository and relevant documentation.

## Technical requirements

- Make the site suitable for **GitHub Pages**: static output, no server, no secrets, and no runtime dependency on an LLM-Tron instance.
- Handle the repository's Pages base path correctly, including assets and internal links.
- Use a lightweight stack appropriate to the result. Keep the project easy to maintain and document how to run it locally and build it.
- Make installation commands selectable and copyable, with clear feedback.
- Verify the production build and check desktop and mobile layouts.
- Keep claims grounded in the repository. Don't promise unsupported hardware, model formats, multi-GPU training, or other capabilities.

Deliver the finished site and a short explanation of how to publish it with GitHub Pages. Do not deploy or alter the running LLM-Tron application.
