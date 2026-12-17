# Working on this repository

## From branch to release

1. **The owner decides when a branch is ready for a pull request.** Don't open one before they say so.
2. **Then open the pull request into `main`** and watch its build (the **Build the app** workflow: tests, Mac and
   Windows builds, launch test).
3. **If the build fails:** find the root cause, fix it, push, and let the build run again. A failure with no steps
   run (for example "job was not acquired by Runner", GitHub capacity) gets one re-run of the failed jobs.
   Never skip or disable a test to get green.
4. **If the build passes:** merge the pull request into `main` with a merge commit, no further approval needed.
   The merge publishes a new release on its own: the next patch version after the latest `v*` tag, or a bigger step
   with the label `release:minor` / `release:major` (`release:skip` for none).
5. **Watch the release build** on `main` until it passes and the release shows both zips
   (`HealthPosters-Mac.zip`, `HealthPosters-Windows.zip`). If it fails, fix it on a new branch, open a pull
   request for the fix, and follow the same steps.

## Private data

Never commit, publish or send anyone's health export, or anything derived from it (hike coordinates, screenshots of
real data), to an outside service. Test with the sample data or locally only.

## Commits

Every commit is authored and committed as **Himanjal Sharma <himanjalsharma1@gmail.com>**, the address GitHub links
to the `himanjal` profile, so commits look exactly like the owner's own: no `Co-Authored-By`, `Claude-Session` or
other attribution lines in commit messages, and no bot or no-reply author addresses. Before committing, check
`git config user.name` and `git config user.email` and set them if they differ.
