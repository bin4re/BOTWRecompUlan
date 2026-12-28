// Linux recovery journal for game changes between two Commits. The save parent must be trusted and local.
// Keep a sibling .lock file open to exclude other cooperating processes. Durability requires working fsync.
//
// Before the first change of a file in a commit window (a write, a truncate, a delete, a rename, a create) the file's
// content is copied into <save>.journal/data/ and a line is appended (and synced) to <save>.journal/manifest; what is
// created in the window is listed there too ("N"), so it can be removed. Commit syncs every file the window touched and
// the folders, then renames the journal to <save>.journal.done (a durable marker: the data is on storage) and deletes
// it. A mount that finds <save>.journal still there rolls the save back to the last Commit; <save>.journal.done is just
// deleted. The caller serialises everything (fs.c: save_mutex).
#ifndef SAVE_JOURNAL_H
#define SAVE_JOURNAL_H
#include <stdbool.h>
#include <stdint.h>

typedef struct SaveJournal SaveJournal;

// The journal of a save folder (one per path; made once, lives to the end of the process)
SaveJournal *sj_open(const char *root);
// A journal left by an earlier run is finished: 1 = rolled back (the last Commit's save is back), 2 = a finished commit's
// leftovers removed, 0 = nothing to do (or this run's commit window is still open: its changes are the game's), -1 = failed
int sj_recover(SaveJournal *j);
// The window's number: changes each time the window closes. A file whose own number equals it was already journaled.
uint32_t sj_epoch(const SaveJournal *j);
// Called before a change. On failure stop the operation and mark the window failed.
void sj_fail(SaveJournal *j);
bool sj_before_write(SaveJournal *j, const char *path);          // write, truncate: the file's content
bool sj_before_create(SaveJournal *j, const char *path);         // a new file or folder (nothing if it exists)
bool sj_before_remove(SaveJournal *j, const char *path);         // delete a file, folder or a whole tree
bool sj_before_rename(SaveJournal *j, const char *from, const char *to);
// Commit syncs the save before renaming the journal. If the final parent sync fails the outcome is uncertain.
bool sj_commit(SaveJournal *j);
// A window's changes are in the journal (nothing committed yet)
bool sj_active(const SaveJournal *j);

#endif
