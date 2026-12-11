/* (z) the member-extent assumption and the type depth (design.md 5, 8): member Deep has a type nested
 * deeper than the depth to which a type is followed to see whether it holds a pointer. A callee with no code
 * in the build gets Deep: the type is taken as holding a pointer (counted in params.limits hits
 * pointer_type_depth), the assumption is not applied and the call through the table is not bound. */
#include "cfe_stub.h"

typedef struct Wrap
{
    const char *Name;
    void (*Fn)(struct Wrap *W);
} Wrap_t;
typedef struct
{
    uint32 V;
} D0;
typedef struct
{
    D0 In;
} D1;
typedef struct
{
    D1 In;
} D2;
typedef struct
{
    D2 In;
} D3;
typedef struct
{
    D3 In;
} D4;
typedef struct
{
    D4 In;
} D5;
typedef struct
{
    D5 In;
} D6;
typedef struct
{
    D6 In;
} D7;
typedef struct
{
    D7 In;
} D8;
typedef struct
{
    D8 In;
} D9;
typedef struct
{
    D9 In;
} D10;
typedef struct
{
    D10 In;
} D11;
typedef struct
{
    D11 In;
} D12;
typedef struct
{
    D12 In;
} D13;
typedef struct
{
    D13 In;
} D14;
typedef struct
{
    D14 In;
} D15;
typedef struct
{
    D15 In;
} D16;
typedef struct
{
    D16 In;
} D17;
typedef struct
{
    D17 In;
} D18;
typedef struct
{
    D18 In;
} D19;
typedef struct
{
    D19 In;
} D20;
typedef struct
{
    D20 In;
} D21;
typedef struct
{
    D21 In;
} D22;
typedef struct
{
    D22 In;
} D23;
typedef struct
{
    D23 In;
} D24;
typedef struct
{
    D24 In;
} D25;
typedef struct
{
    D25 In;
} D26;
typedef struct
{
    D26 In;
} D27;
typedef struct
{
    D27 In;
} D28;
typedef struct
{
    D28 In;
} D29;
typedef struct
{
    D29 In;
} D30;
typedef struct
{
    D30 In;
} D31;
typedef struct
{
    D31 In;
} D32;
typedef struct
{
    D32 In;
} D33;
typedef struct
{
    D33 In;
} D34;
typedef struct
{
    D34 In;
} D35;
typedef struct
{
    uint32  Count;
    D35     Deep;
    Wrap_t  Tbl[2];
} App_t;

/* no module of the build defines it */
void UnseenDeep(D35 *D);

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
    for (i = 0; i < 2; ++i)
    {
        *W = INIT[i];
        ++W;
    }
    UnseenDeep(&AppData.Deep);
    W = AppData.Tbl;
    for (i = 0; i < 2; ++i)
    {
        Dispatch(W);
        ++W;
    }
}
