/* (r) parameters of functions called through a pointer: bound to the indirect call when every
 * target of the call is a function constant (or null) and the function's address does not escape. */
#include "cfe_stub.h"

typedef struct
{
    const char *Name;
    void (*Fn)(const char *Name);
} Entry_t;

static CFE_TBL_Handle_t H[4];

static void ShareA(const char *Name)
{
    CFE_TBL_Share(&H[0], Name);
}

static void ShareB(const char *Name)
{
    CFE_TBL_Share(&H[1], Name);
}

static const Entry_t ENTRIES[3] = {{"OWNER.A", ShareA}, {"OWNER.B", ShareB}, {"OWNER.N", 0}};

/* targets read from a constant table: ShareA, ShareB or null */
void RunAll(void)
{
    for (int i = 0; i < 3; ++i)
    {
        if (ENTRIES[i].Fn)
        {
            ENTRIES[i].Fn(ENTRIES[i].Name);
        }
    }
}

/* a pointer that other modules write: the call is not resolved, and a function stored there escapes */
extern void (*ExternalHook)(const char *Name, int Flag);
static void ShareC(const char *Name, int Flag)
{
    CFE_TBL_Share(&H[2], Name);
}
void CallExternalHook(void)
{
    ExternalHook("OWNER.C", 1);
}
void UseC(void)
{
    ExternalHook = ShareC;
}

/* a function that a call with unknown targets and as many arguments could reach is not bound */
extern int32 (*UnknownCheck)(const char *P, const char *Q);
static int32 CheckOne(const char *P, const char *Q)
{
    CFE_TBL_Share(&H[2], P);
    return 0;
}
static int32 (*const CHECKS[1])(const char *, const char *) = {CheckOne};
void RunChecks(void)
{
    CHECKS[0]("OWNER.K", "");
    UnknownCheck("OWNER.U", "");
}

/* the address escapes: passed to an API as a callback */
static int32 Validate(void *TblPtr)
{
    CFE_TBL_Share(&H[3], (const char *)TblPtr);
    return 0;
}
static int32 (*const VALIDATORS[1])(void *) = {Validate};
void RegisterIt(void)
{
    CFE_TBL_Register(&H[3], "Tbl", 4, 0, Validate);
    VALIDATORS[0]("OWNER.V");
}

/* another number of arguments than the target has: not bound */
static void (*const WRONG[1])(const char *, int) = {(void (*)(const char *, int))ShareB};
void CallWrong(void)
{
    WRONG[0]("OWNER.W", 3);
}
