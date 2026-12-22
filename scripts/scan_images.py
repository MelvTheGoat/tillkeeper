"""Look for serious known security holes in the images that we build.

Only holes with a fix count, because we can do something about those. The base system also has some
that nobody has fixed yet. Grype, an open scanner, does the work.
"""

import subprocess

GRYPE = (
    "ghcr.io/anchore/grype@sha256:4a04a5aa499cf7b31034a7a64adc098d642ab35b76535db878503dfacf8e9a77"
)
LIST = ["docker", "compose", "--profile", "*", "config", "--images"]


def main() -> None:
    """Scan each image. The exit code is 1 if one has a hole that must be fixed."""
    listed = subprocess.run(LIST, capture_output=True, text=True, check=True)  # noqa: S603 - every word is ours
    images = {name for name in listed.stdout.split() if name.startswith("tillkeeper-")}
    # The volume keeps the list of holes, so that the next run does not download it again.
    mounts = ["-v", "/var/run/docker.sock:/var/run/docker.sock", "-v", "grype:/db"]
    scan = ["docker", "run", "--rm", *mounts, "-e", "GRYPE_DB_CACHE_DIR=/db", GRYPE, "--quiet"]
    bad = []
    for image in sorted(images):
        print(image, flush=True)
        found = subprocess.run([*scan, f"docker:{image}", "--only-fixed", "--fail-on", "high"])  # noqa: S603 - we read the exit code
        if found.returncode:
            bad.append(image)
    if bad:
        raise SystemExit(f"Fix the serious holes in: {', '.join(bad)}")


if __name__ == "__main__":
    main()
