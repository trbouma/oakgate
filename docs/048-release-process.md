# Publishing an OakGate release

Use commits for everyday changes, annotated Git tags for tested milestones
and GitHub releases for versions people can install. A milestone can have a
tag without a download. Publish a release when there is a package to share.

## Choose the component and version

Keep the components in one repository and version each independently.
A tag identifies the entire source tree at one commit. Its prefix names
the component being distributed.

| Component | Tag example | Status of example |
| --- | --- | --- |
| Android POS | `oakgate-pos-android-v0.6` | [Published pilot](https://github.com/trbouma/oakgate/releases/tag/oakgate-pos-android-v0.6) |
| Android wallet | `oakgate-wallet-android-v0.3` | [Published pilot](https://github.com/trbouma/oakgate/releases/tag/oakgate-wallet-android-v0.3) |
| Server | `oakgate-v1.0.0` | Illustrative |
| Future iOS POS | `oakgate-pos-ios-v0.1` | Illustrative |
| Future iOS wallet | `oakgate-wallet-ios-v0.1` | Illustrative |

Choose a new version for changed binaries. Keep published tags and assets
in place so an operator can identify the exact build used at a terminal.
For an Android update, increase the version code and preserve the package
name and signing identity. Check shared Android changes against both apps.

## Prepare a candidate

1. Record the changes, prerequisites and known limits. For POS, specify the
   hosted origin, deployed server revision or script hashes, configuration
   differences and required NFC capabilities. Verify the origin trusts the
   app signing certificate. See the [v0.6 deployment record](047-android-pos-nfc-milestone.md#preserved-artifact-and-deployment).
2. Build and sign using the [POS build guide](https://github.com/trbouma/oakgate/blob/main/android/pos/README.md).
   Keep signing keys, credentials and device data out of Git and release assets.
3. Run relevant unit tests, lint and integration tests. Exercise the signed
   candidate on a phone with a test wallet and disposable card. Check a fresh
   install and an upgrade. Record issuance, matching read-back, balance,
   record presentation and payment separately. Identify the build for each
   result and flag any checks carried forward or skipped.
4. Archive the tested APK in a new version directory under `android/releases/`.
   Generate `SHA256SUMS` there with `shasum -a 256 oakgate-pos-0.7.apk > SHA256SUMS`,
   substituting the filename. Verify the signature and checksum. Preserve the
   exact bytes through publication.
5. Commit the code, milestone report, APK and checksum together. Review the
   diff and confirm a clean working tree on the intended commit. Run
   `poetry run mkdocs build --strict` for the docs.

## Publish and check

The commands below illustrate a **future** POS v0.7. Adjust the version,
paths and branch for the reviewed candidate. Run from the repository root
with GitHub CLI authenticated. Prepare the release notes outside the archive
with changes, installation steps, compatibility, test results, known risks
and a link to the milestone report.

~~~sh
version=0.7
tag="oakgate-pos-android-v$version"
archive="android/releases/pos-$version"
apk="oakgate-pos-$version.apk"
git status --short --branch
git show --stat HEAD
~~~

After review, confirm HEAD is the intended main commit and the tag is unused.
Publish the branch and tag together, then attach the archived files.

~~~sh
git tag -a "$tag" -m "OakGate POS for Android v$version" HEAD &&
git push --atomic origin HEAD:refs/heads/main "refs/tags/$tag" &&
gh release create "$tag" --verify-tag --title "OakGate POS for Android v$version" \
  --notes-file "$HOME/oakgate-pos-$version-notes.md" "$archive/$apk" "$archive/SHA256SUMS"
~~~

Check that the remote tag resolves to the reviewed commit. Download both
assets to a fresh directory and compare the APK with the original.

~~~sh
git rev-parse "$tag^{}"
git ls-remote origin "refs/tags/$tag^{}"
download=$(mktemp -d) &&
gh release download "$tag" --dir "$download" -p "$apk" -p SHA256SUMS &&
(cd "$download" && shasum -a 256 -c SHA256SUMS) &&
cmp "$archive/$apk" "$download/$apk"
~~~

Link the verified release from [Releases and downloads](releases.md).
Pushing to main triggers the documentation workflow. Publishing a GitHub
release does not deploy the POS service or update installed phones.

## Verify a download

For the published pilot, download the APK and SHA256SUMS from the
[v0.6 release](https://github.com/trbouma/oakgate/releases/tag/oakgate-pos-android-v0.6)
into the same directory. Run the first command there. With Android SDK
Build Tools on your path, also run the second.

~~~sh
shasum -a 256 -c SHA256SUMS
apksigner verify --verbose --print-certs oakgate-pos-0.6.apk
~~~

The checksum checks the file contents. Compare the signer's certificate
fingerprint against the [recorded signing identity](047-android-pos-nfc-milestone.md#preserved-artifact-and-deployment).
Stop if either check fails.

## If a release fails

Record the affected versions and warn operators in the release notes.
Compare the failing build with the tagged source and check the live service
against the deployment record. Reproduce on a separate test device before
changing a live terminal. Android may block a downgrade, and reinstalling an
APK cannot restore a previous server deployment. Publish a corrected build
with a new version and link it from the affected release.
