/* (z) the member-extent assumption (design.md 5), module one of a build: a variable of external linkage that
 * no other module references holds a table of handlers and a message. Calls to functions of another module
 * (z_member_callee.c) receive the address of a member of that variable: the message header (folded into
 * the address of the variable: the callee's parameter type says it is a member) and a counter. Each such
 * call reaches only its member, so the handlers' addresses do not leave the module and the call through the
 * table is bound and pinned. The same body with -DWHOLE passes the whole variable (z_member_whole.c), and
 * with -DGRAB passes the counter to a function that steps back to the whole variable (z_member_grab.c). */
#include "cfe_stub.h"

char *strncpy(char *dst, const char *src, unsigned long n);

typedef struct
{
    uint32 Words[2];
} Hdr_t;
typedef struct
{
    Hdr_t  Hdr;
    uint32 Payload[4];
} Pkt_t;
typedef struct Wrap
{
    const char *Name;
    void (*Fn)(struct Wrap *W);
} Wrap_t;
typedef struct
{
    Pkt_t  Pkt;
    uint32 Count;
    Wrap_t Tbl[2];
} App_t;

/* functions of the other module */
void MsgInit(Hdr_t *H, unsigned long Size);
void Touch(uint32 *C);
void TakeWhole(App_t *A);
void Grab(uint32 *C);

static CFE_TBL_Handle_t H;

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
static const Wrap_t INIT[2] = {{"OWNER.A", HandA}, {"OWNER.B", HandB}};
App_t               AppData;

void Dispatch(Wrap_t *W)
{
    if (W->Fn)
    {
        W->Fn(W);
    }
}

void Setup(void)
{
    Wrap_t *W = AppData.Tbl;
    int     i;
    MsgInit(&AppData.Pkt.Hdr, sizeof(AppData.Pkt));
    Touch(&AppData.Count);
#ifdef WHOLE
    TakeWhole(&AppData);
#endif
#ifdef GRAB
    Grab(&AppData.Count);
#endif
    for (i = 0; i < 2; ++i)
    {
        *W = INIT[i];
        Dispatch(W);
        ++W;
    }
}
