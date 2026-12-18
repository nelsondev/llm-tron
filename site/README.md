# LLM-Tron website

This directory is a standalone static site. It has no runtime dependencies and does not connect to an LLM-Tron installation. All site assets use relative paths so the site works at `/llm-tron/` on GitHub Pages as well as at the domain root.

For local preview, from the repository root:

```sh
python3 -m http.server 8000 --directory site
```

Visit http://localhost:8000. To prepare the production artifact, run `python3 site/build.py`; the static output is written to `site/dist/`. No packages need to be installed.

To publish, push this repository to GitHub, open **Settings → Pages**, and select **GitHub Actions** as the source. The included workflow builds and publishes the site on pushes to `main` that change the site or workflow; it can also be run manually. Publishing is not performed by the build script.
