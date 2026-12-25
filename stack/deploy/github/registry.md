# Push a container image to GitHub's registry

[`registry.yml`](registry.yml) builds your `Containerfile` when you push a tag, and pushes the image to `ghcr.io/OWNER/REPO:TAG`.

1. Copy `registry.yml` to `.github/workflows/registry.yml` in your repository.
2. Set `CONTAINERFILE`. For the `notes` app of [`stack/cloud`](../../cloud/README.md): `stack/cloud/Containerfile`.
3. `git tag v1.0.0 && git push origin v1.0.0`

For a proved program, add the two `setup-rattle` steps of [`release.yml`](release.yml) before `Build`, and use this `Containerfile` (the program is statically linked):

```dockerfile
FROM scratch
COPY target/prove/bin/app /app
USER 65534:65534
ENTRYPOINT ["/app"]
```

| Know this | |
|---|---|
| Who can pull | A new package is private: change it on the package's page |
| The first push | It can be answered `denied` for a new package; the workflow tries once more |
| Attestation (public repositories) | `gh attestation verify oci://ghcr.io/OWNER/REPO:TAG --repo OWNER/REPO` |

The image is built before the job logs in, so nothing that the build runs can use the token.

## What has run

On 2026-12-25, in a private repository: the image of `stack/cloud` and the image of a proved program were pushed, pulled again and run (`/health` answered `ok`; the program printed its line). The second push was needed for each new package. The attestation step was skipped there, so it has not run.
