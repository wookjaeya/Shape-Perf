/* (zc) a module of the build that sends messages, for zc_base.c (G2, design.md 5). CFE_SB_TransmitMsg copies as
 * many bytes of the message as its header gives (apis_fixture.json message_size: copies_by_size, the memcpy line
 * below), keeps the message address in a stack object of its own and prints it from there. */
#include "cfe_stub.h"
#include "zc_types.h"

void *memcpy(void *dst, const void *src, unsigned long n);

typedef struct Txn
{
    const void  *Ref; /* the message address, kept to be printed */
    int          Ok;
    struct Txn  *Next;
} Txn_t;
static uint8 Out[64];
static void  TxnInit(Txn_t *T, const void *Ref)
{
    T->Ref = Ref;
    T->Ok  = Ref != 0;
}
static void TxnReport(const Txn_t *T)
{
    if (!T->Ok)
        CFE_EVS_SendEvent(1, 2, "bad message 0x%lx", (unsigned long)T->Ref);
}
CFE_Status_t CFE_SB_TransmitMsg(const void *MsgPtr, _Bool IsOrigination)
{
    Txn_t         Txn;
    unsigned long Size;
    TxnInit(&Txn, MsgPtr);
    Size = ((unsigned long)((const uint8 *)MsgPtr)[4] << 8 | ((const uint8 *)MsgPtr)[5]) + 7;
    if (Txn.Ok && Size <= sizeof(Out))
        memcpy(Out, MsgPtr, Size); /* the length the header gives */
    TxnReport(&Txn);
    return 0;
}

/* the same, but the stack object's own address is kept in it (its address leaves the function's sight) */
static void TxnInitSelf(Txn_t *T, const void *Ref)
{
    T->Ref  = Ref;
    T->Ok   = Ref != 0;
    T->Next = T;
}
CFE_Status_t SendKeep(const void *MsgPtr)
{
    Txn_t Txn;
    TxnInitSelf(&Txn, MsgPtr);
    TxnReport(&Txn);
    return 0;
}

/* writes the time into the secondary header of a message */
void StampMsg(void *MsgPtr)
{
    ((uint8 *)MsgPtr)[6] = 1;
}

/* the address received formatted as an integer into a buffer (G3, design.md 5): snprintf is a format function
 * and strlen a function that only reads strings (apis_fixture.json format_functions, read_only_functions) */
unsigned long strlen(const char *s);
void          ShowAddr(uint32 *C)
{
    char Buf[40];
    snprintf(Buf, sizeof(Buf), "at 0x%lx", (unsigned long)C);
    if (strlen(Buf) > 0)
        CFE_EVS_SendEvent(1, 2, "%s", Buf); /* only printed */
}
char Kept[40];
void ShowAddrKept(uint32 *C)
{
    char Buf[40];
    snprintf(Buf, sizeof(Buf), "at 0x%lx", (unsigned long)C);
    strncpy(Kept, Buf, sizeof(Kept)); /* the text is copied out */
}
static void FormatInto(char *Out, uint32 *C)
{
    snprintf(Out, 40, "at 0x%lx", (unsigned long)C); /* the buffer is the caller's */
}
void ShowAddrParam(uint32 *C)
{
    char Buf[40];
    FormatInto(Buf, C);
    CFE_EVS_SendEvent(1, 2, "%s", Buf);
}
uint8 Seen8;
void  ShowAddrRead(uint32 *C)
{
    char Buf[40];
    snprintf(Buf, sizeof(Buf), "%lx", (unsigned long)C);
    Seen8 = (uint8)Buf[2]; /* the text is read */
}
void ShowAddrString(uint32 *C)
{
    char Buf[40];
    snprintf(Buf, sizeof(Buf), "%s", (const char *)(unsigned long)C); /* read through by %s */
    CFE_EVS_SendEvent(1, 2, "%s", Buf);
}

/* the function stores the address of its stack object itself (the object leaves the function's sight) */
Txn_t       *LastTxn;
CFE_Status_t SendKeepDirect(const void *MsgPtr)
{
    Txn_t Txn;
    TxnInit(&Txn, MsgPtr);
    LastTxn = &Txn;
    TxnReport(&Txn);
    return 0;
}
/* the stack object is given to a helper that copies its bytes out */
Txn_t       TxnCopy;
static void CopyTxn(const Txn_t *T)
{
    memcpy(&TxnCopy, T, sizeof(*T));
}
CFE_Status_t SendCopyOut(const void *MsgPtr)
{
    Txn_t Txn;
    TxnInit(&Txn, MsgPtr);
    CopyTxn(&Txn);
    return 0;
}
