# Changelog

## [Unreleased]

## [0.1.2_alpha] - 2026-12-19

The simulator guide now covers a prototype for native USB uploads.
It tests FB2 imports against an ARM64 recording controller. In separate
tests on the Paper Pro simulator (3.27.1.0), the stock USB interface put
four of eight EPUBs in the wrong folder when clients selected different
folders. The package doesn’t enable FB2 uploads through that interface.

## [0.1.1_alpha] - 2026-12-18

The release workflow now passes the signing key directly to the APK build
on `main`. The previous alpha stopped before publication. GitHub checks now
use shorter names, such as `Test / Verify web imports`.

This alpha targets Paper Pro firmware 3.27.1.0. We’ve tested it in the
simulator only. Back up your originals before using `vellum purge`: it
deletes the private FB2 library.

## [0.1.0_alpha] - 2026-12-17

On the Paper Pro simulator (3.27.1.0), you can now open `.fb2` books in
the built-in reader. `fb2d` converts each book to EPUB, adds it to **My files**
and keeps the original FB2 in a private library. Importing the same bytes
again leaves the book, its folder and your annotations in place.

The Vellum package passed install, reboot, upgrade and removal tests in
the simulator. We haven’t tested it on a physical tablet or with cloud sync.
Back up your originals before running `vellum purge remarkable-fb2`.
Purge deletes the private library. Ordinary removal keeps it.
