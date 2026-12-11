# How a change is made

Five roles. Each role on a change is held by a different agent.

- **Planner**: turns a ticket into a brief, reproduces findings, writes fix briefs, posts review comments.
- **Builder**: makes the change on a branch and opens the pull request.
- **Reviewer**: hunts for a wrong answer and writes one comment.
- **Auditor**: reads the change's comments against its code and commits the cuts.
- **Owner**: merges.

## Steps

1. **Brief.** Done when every criterion names where its evidence is seen, and the brief says what is out of scope. The brief names where each fact it or a ticket states came from. A change to `checks/` lands as its own pull request first, a change to the shared test harness (`tests/rehearsal/`) is its own commit, ahead of the code that needs it (`./checks/all.sh` refuses a commit that changes both), and two open branches never change the same code, `checks/` or `tests/rehearsal/` file (a document that **Docs with the change** names is exempt, a script's header is not); the brief names the files the builder owns.
2. **Build.** Done when every hosted check is green at the head commit and the sections of `.github/pull_request_template.md` are filled. The builder writes the pull-request text after the last fix round, so the final review round reads it.
3. **Review.** Done when every row of the hostile-case tables that applies is tried, every rule in `CODING_STANDARDS_SHARED.md` and `CODING_STANDARDS.md` is answered once, as **Done when every rule is answered** says, and the rules on the review itself are followed, and the comment gives one verdict for the exact commit. The reviewer reads the pull-request text as part of the change, and before handing back runs the private-text check (the owner's scan of a text for private paths, names, contact details and links, run before the text is made public) on the file the review is written to, and puts facts about the machine it worked on in its hand-back, not in that file. The standards files also hold the round rules: **Rounds** in `CODING_STANDARDS.md`, **Same class twice means redesign** and **Third round means name the pattern** in the shared file.
   For a gap in the boundary around the executor, already on `main` or opened by the change, the review follows `CODING_STANDARDS.md`, **Boundary gaps**.
4. **Post.** Done when the planner has read the comment against the public rule in `AGENTS.md` and it is on the pull request.
5. **Fix.** Done when each defect is reproduced by the planner, or returned to the reviewer as not reproduced; the fix brief gives the defect, its reproduction and the constraint the fix must keep, and the fix itself is the builder's; the builder's fix sits in commits on top; and the hosted checks are green again. Then step 3.
6. **Audit.** After the last review's "ready to merge". Done when the auditor has read every comment and docstring the change adds or touches against the code at the head commit and cut each one that fails **Comments give reasons** (corrected only where a reason would be lost), and cut each document line the change adds or touches that is untrue or names something that is gone, with the cuts under `tests/rehearsal/` in a commit of their own, apart from the cuts elsewhere (`./checks/all.sh` refuses a commit that touches both); and the planner has read the auditor's commits and confirmed each changes words only, with the hosted checks green. That confirmation stands for a review of those commits; the verdict merged on is the last review's.
7. **Merge.** The owner merges on "ready to merge". Done when each note from the reviews is filed as follow-up work, where the planner keeps it.

## Public text

Every commit message is public: it holds no `Claude-Session:` line or `claude.ai` link, no email address other than a `users.noreply.github.com` address or `noreply@anthropic.com`, and no path under a home folder. `./checks/all.sh` refuses a branch whose new commit messages break this (`checks/commitmsgs.py`); commits already on `main` are not checked.

## After every merge

The planner asks of each finding: could a machine have caught this? One that could becomes a check in the next pull request.
