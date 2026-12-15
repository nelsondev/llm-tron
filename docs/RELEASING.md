# Container releases

Push a `v`-prefixed tag to run the release workflow, or run it manually from the default branch and provide an existing tag. One job builds the web image and NVIDIA worker image, publishes them as versioned packages at `ghcr.io/<owner>/<repo>/web` and `ghcr.io/<owner>/<repo>/worker`, and attaches compressed Docker archives and checksums to the corresponding GitHub release. Archives are also available as workflow artifacts for seven days. The worker archive is split into parts to fit GitHub release asset limits; join the parts as described in the release README before loading it.

The workflow uses the repository's `GITHUB_TOKEN` with package and release permissions. Registry package visibility and any existing package access must be configured in GitHub if necessary. The NVIDIA worker requires a compatible GPU runtime; it is not the ROCm, Intel, or macOS worker build.

For a manual run, select **images only** to publish the image tags without replacing existing release assets.

For an intentional image-only republish from a different source, supply its full commit SHA as `source_commit` and select **images only**. The source revision is recorded in the OCI image label. This does not move the Git tag or replace release archives; those will continue to contain the original tagged source and images. Normally, publish a new version tag instead.
