# Publishing this repository on GitHub (first time)

1. Create an empty repository on GitHub named `nitya-soochna` (Public, no README/licence — they are here).
   Note your account name and replace `REPLACE_WITH_YOUR_ACCOUNT` in README.md, CITATION.cff and
   python_backend/dist/index.html (search the folder for that text).
2. Install Git for Windows (git-scm.com) if needed, then in a command window inside this folder:

       git init -b main
       git config user.name "Ashish Kumar Srivastava"
       git config user.email "library@csjmu.ac.in"
       git add -A
       git commit -m "Nitya Soochna v1.0.0 - first public release under AGPL-3.0-or-later"
       git tag v1.0.0
       git remote add origin https://github.com/<your-account>/nitya-soochna.git
       git push -u origin main --tags

   (GitHub asks you to sign in in the browser the first time.)
3. On GitHub: Releases → "Draft a new release" → choose tag v1.0.0 → title "Nitya Soochna v1.0.0" →
   paste RELEASE_NOTES_v1.0.0.md → attach NityaSoochna_v1.0.0_release.zip → Publish.
4. Optional, for a citable DOI: sign in to zenodo.org with GitHub → "GitHub" in your Zenodo settings →
   switch the repository on → create the release (or re-publish it). Zenodo archives the release and gives
   a DOI; add it to CITATION.cff (`doi:`) and to the README citation line.
5. Check the repository page shows "AGPL-3.0 license" beside the description — GitHub detects LICENSE.

Never commit: python_backend/settings.json, .credkey, newspapers_state.json, archive.db, clippings/,
reports/, logs/ — .gitignore already excludes them. Check `git status` before every push.
