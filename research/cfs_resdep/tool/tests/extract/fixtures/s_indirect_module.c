/* (s) the rule "module". (1) A callback read from a row that an externally visible dispatcher receives,
 * in a table whose first member's address goes to a function the module does not define: the target has an
 * alternative through the dispatcher's parameter (callers in other modules) and a writer of unknown extent,
 * and the table's address leaves the module, so the callback is not bound under either rule.
 * (2) A callback read through the parameter of an externally visible runner from a constant table whose
 * address stays in the module: only the alternative through the parameter is set aside under "module"; the
 * callback is bound, and the call still keeps the writes of a call through a pointer to its arguments
 * (another target may come from another module). */
#include "cfe_stub.h"

typedef struct
{
    CFE_TBL_Handle_t Handle;
    const char      *Name;
    void (*Fn)(void *W);
} Wrap_t;

extern void Touch(void *p);

static void Handle1(void *W)
{
    Wrap_t *w = W;
    CFE_TBL_Share(&w->Handle, w->Name);
}

static Wrap_t Wraps[2] = {{0, "OWNER.One", Handle1}, {0, "OWNER.Two", Handle1}};

void Dispatch(Wrap_t *w)
{
    w->Fn(w);
}

void DispatchAll(void)
{
    Touch(&Wraps[0].Handle);
    for (int i = 0; i < 2; ++i)
    {
        Dispatch(&Wraps[i]);
    }
}

typedef struct
{
    void (*Fill)(char *Buf);
} Ops_t;

static CFE_TBL_Handle_t Hb;
static char             Buf[16] = "OWNER.Buf";

static void Keep(char *P)
{
    (void)P;
}

static const Ops_t OPS = {Keep};

void Run(const Ops_t *o)
{
    o->Fill(Buf);
    CFE_TBL_Share(&Hb, Buf);
}

void RunLocal(void)
{
    Run(&OPS);
}
