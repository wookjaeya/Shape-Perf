/* (zg) the code argument of CFE_MSG_SetFcnCode passed down a chain of static wrappers, and guards on values read
   through such chains: used for the depth cuts of recorded calls, of calls of functions of the module and of the
   stores that guard operands read (design.md 3.10, 3.14). */
#include "cfe_stub.h"

typedef struct
{
    uint8 Header[8];
} APP_Cmd_t;

CFE_Status_t CFE_MSG_SetFcnCode(void *MsgPtr, uint16 FcnCode);

static APP_Cmd_t Cmd;
static uint16    Mode;

static void Level3(uint16 Code)
{
    if (Code != 0)
    {
        CFE_MSG_SetFcnCode(&Cmd, Code);
    }
}

static void Level2(uint16 Code)
{
    if (Mode != 0)
    {
        Level3(Code);
    }
}

static void Level1(uint16 Code)
{
    Level2(Code);
}

static void Configure3(uint16 M)
{
    if (M > 2)
    {
        Mode = M;
    }
}

static void Configure2(uint16 M)
{
    Configure3(M);
}

static void Configure1(uint16 M)
{
    Configure2(M);
}

void Start(void)
{
    Configure1(5);
    Level1(7);
}
