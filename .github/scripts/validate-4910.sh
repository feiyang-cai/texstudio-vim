#!/usr/bin/env bash
# Disposable Actions checkout only. Reproduce the reviewed source fixture,
# then restore the independently pinned test and packaging controls.
set -euo pipefail
[[ "$GITHUB_EVENT_NAME" == push && "$GITHUB_REF" == refs/heads/validation/texstudio-4.9.10 ]]
git diff --quiet
git diff --cached --quiet
base=186611bcb2e942dd13d65bcfc64eafd7618938d2
upstream=429bdae2e446c5cca42fcee3454965446a62c52c
trusted=066c2c8c09e9995129efdc903d3480a8e9c72255
# Keep the prior fork release out of git describe while checking its exact identity.
[[ $(git rev-parse HEAD) == "$GITHUB_SHA" ]]
git fetch --no-tags --unshallow origin "$GITHUB_SHA" \
  refs/tags/texstudio-vim-4.9.9-r1.1:refs/validation/published-base
[[ $(git rev-parse 'refs/validation/published-base^{}') == "$base" ]]
git merge-base --is-ancestor 65de45c31bbc4da8e018842b8a25e6266be1372c "$base"
git fetch --no-tags https://github.com/texstudio-org/texstudio.git refs/tags/4.9.10:refs/tags/4.9.10
[[ $(git rev-parse 'refs/tags/4.9.10^{}') == "$upstream" ]]
auto=$(git merge-tree --write-tree "$base" "$upstream")
[[ "$auto" == 1a9d92b2cf81d3edbe21e878c25410831e97583c ]]
tree=$(
  export GIT_INDEX_FILE="$RUNNER_TEMP/validation-4910-$$.index"
  git read-tree "$auto"
  git restore --staged --source="$base" -- .github/workflows/cd.yml
  git restore --staged --source="$trusted" -- VIM_TESTING.md src/viminputbinding.cpp \
    src/tests/latexeditorview_t.cpp src/tests/latexeditorview_t.h
  # Remove the single extra blank line at EOF.
  blob=$(git show "$auto:completion/LuaCJK.cwl" | sed '$d' | git hash-object -w --stdin)
  git update-index --cacheinfo "100644,$blob,completion/LuaCJK.cwl"
  git write-tree
)
[[ "$tree" == af95c51b5372a81c3909dc0f2e110df7200331ad ]]
git diff --exit-code "$base" "$tree" -- .github RELEASES.md VIM_REVISION
git -c core.whitespace=blank-at-eol,blank-at-eof,space-before-tab,cr-at-eol diff --check "$base" "$tree"
# Use identical Git metadata on each runner so smoke tests can check the binary.
fixture=$(git hash-object -t commit -w --stdin <<COMMIT
tree $tree
parent $base
parent $upstream
author Local source simulation <local@invalid> 1795212000 +0000
committer Local source simulation <local@invalid> 1795212000 +0000

Local-only TeXstudio 4.9.10 source validation fixture
COMMIT
)
[[ "$fixture" == d6e3a259b174171faf6d5976613bd66db82fb510 ]]
{
  git checkout --detach "$fixture"
  git restore --source="$trusted" --staged --worktree -- .github
  git diff --exit-code "$trusted" -- .github
  git diff --exit-code "$fixture" -- . ':(exclude).github'
  [[ $(git describe --tags --abbrev=0) == 4.9.10 ]]
  (
    cd .github
    . scripts/get-version.sh
    [[ "$GIT_VERSION" == 4.9.10-r1.1 && "$fixture" == "$GIT_HASH"* ]]
  )
  printf 'Validation only. Source %s, tree %s, controls %s. No release authorization.\n' \
    "$fixture" "$tree" "$trusted" | tee -a "$GITHUB_STEP_SUMMARY"
}
