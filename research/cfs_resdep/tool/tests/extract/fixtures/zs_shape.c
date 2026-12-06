/* (zs) shapes of a table of handlers that the current rules bind without pinning, or do not bind (design.md 3.12,
 * open limits; found by the audit's synthetic cases). Rows {Name, Fn}; each handler shares the table named in its
 * row. The behaviour is pinned as it is now; it is a limit, not a goal.
 * 1: the name is a pointer, whole rows are copied with the same index (a pointer and a counter in lockstep): bound
 *    and each handler pinned to its row. Through strncpy the shared name also carries the key '0' (may) from the
 *    zero initializer of the static rows, read without regard to the order of the writes (older than the CS work).
 * 2: the name is an array in the row (char Name[24]) passed to a function of another module: the handler's own
 *    parameter is not placed while its binding is undecided, so the handlers' addresses escape: not bound.
 * 3: a loop that advances a row pointer only (*W = INIT[W - Tbl]): bound, not pinned.
 * 4: field-wise copies from rows of another type: bound, not pinned.
 * 5: the handler gets the row number instead of the row: bound, not pinned. */
#include "cfe_stub.h"

#if VARIANT == 2
typedef struct Wrap
{
    uint16 Id;
    char   Name[24];
    void (*Fn)(struct Wrap *W);
} Wrap_t;
#elif VARIANT == 5
typedef struct Wrap
{
    const char *Name;
    void (*Fn)(int Row);
} Wrap_t;
#else
typedef struct Wrap
{
    const char *Name;
    void (*Fn)(struct Wrap *W);
} Wrap_t;
#endif
typedef struct
{
    uint32 Count;
    Wrap_t Tbl[2];
} App_t;

static CFE_TBL_Handle_t H;
static App_t            AppData;

#if VARIANT == 2
static void HandA(Wrap_t *W)
{
    CFE_TBL_Share(&H, W->Name);
}
static void HandB(Wrap_t *W)
{
    CFE_TBL_Share(&H, W->Name);
}
#elif VARIANT == 5
static void HandA(int Row)
{
    char Buf[20];
    strncpy(Buf, AppData.Tbl[Row].Name, sizeof(Buf));
    CFE_TBL_Share(&H, Buf);
}
static void HandB(int Row)
{
    char Buf[20];
    strncpy(Buf, AppData.Tbl[Row].Name, sizeof(Buf));
    CFE_TBL_Share(&H, Buf);
}
#else
static void HandA(Wrap_t *W)
{
    char Buf[20];
    strncpy(Buf, W->Name, sizeof(Buf));
    CFE_TBL_Share(&H, Buf);
}
static void HandB(Wrap_t *W)
{
    char Buf[20];
    strncpy(Buf, W->Name, sizeof(Buf));
    CFE_TBL_Share(&H, Buf);
}
#endif

#if VARIANT != 5
static void Dispatch(Wrap_t *W)
{
    if (W->Fn)
    {
        W->Fn(W);
    }
}
#endif

void ShapeMain(void)
{
#if VARIANT == 1
    static const Wrap_t INIT[2] = {{"OWNER.TblA", HandA}, {"OWNER.TblB", HandB}};
    Wrap_t             *W       = AppData.Tbl;
    int                 i;
    for (i = 0; i < 2; ++i)
    {
        *W = INIT[i];
        Dispatch(W);
        ++W;
    }
#elif VARIANT == 2
    static const Wrap_t INIT[2] = {{1, "OWNER.TblA", HandA}, {2, "OWNER.TblB", HandB}};
    Wrap_t             *W       = AppData.Tbl;
    int                 i;
    for (i = 0; i < 2; ++i)
    {
        *W = INIT[i];
        Dispatch(W);
        ++W;
    }
#elif VARIANT == 3
    static const Wrap_t INIT[2] = {{"OWNER.TblA", HandA}, {"OWNER.TblB", HandB}};
    Wrap_t             *W;
    for (W = AppData.Tbl; W < AppData.Tbl + 2; ++W)
    {
        *W = INIT[W - AppData.Tbl];
        Dispatch(W);
    }
#elif VARIANT == 4
    typedef struct
    {
        void (*Fn)(Wrap_t *W);
        uint16      Id;
        const char *Name;
    } Init_t;
    static const Init_t INIT[2] = {{HandA, 1, "OWNER.TblA"}, {HandB, 2, "OWNER.TblB"}};
    int                 i;
    for (i = 0; i < 2; ++i)
    {
        AppData.Tbl[i].Name = INIT[i].Name;
        AppData.Tbl[i].Fn   = INIT[i].Fn;
        Dispatch(&AppData.Tbl[i]);
    }
#elif VARIANT == 5
    static const Wrap_t INIT[2] = {{"OWNER.TblA", HandA}, {"OWNER.TblB", HandB}};
    int                 i;
    for (i = 0; i < 2; ++i)
    {
        AppData.Tbl[i] = INIT[i];
    }
    for (i = 0; i < 2; ++i)
    {
        if (AppData.Tbl[i].Fn)
        {
            AppData.Tbl[i].Fn(i);
        }
    }
#endif
}
