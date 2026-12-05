/* (z) the other module of the build for z_load_base.c */
#include "cfe_stub.h"
#include "z_load_types.h"

static void Evil(Wrap_t *W)
{
    (void)W;
}
void Peek(uint32 **P)
{
    uint32 *c = *P; /* the pointer the member holds */
    Wrap_t *T = ((App_t *)((char *)c - 4))->Tbl;
    T[0].Fn   = Evil;
    T[0].Name = "EVIL.X";
}
uint32 Seen;
void   Look(uint32 **P)
{
    if (*P != 0)
    {
        Seen = 1;
    }
}
void          *memcpy(void *dst, const void *src, unsigned long n);
static uint32 *Copy;
void           CopyOut(uint32 **P)
{
    memcpy(&Copy, P, sizeof(Copy));
    ((App_t *)((char *)Copy - 4))->Tbl[0].Fn = Evil;
}
void Show(uint32 **P)
{
    CFE_EVS_SendEvent(1, 2, "counter at 0x%lx", (unsigned long)*P); /* only printed */
}

typedef unsigned long uintptr; /* values read from the member that are not pointers, kept (design.md 5) */
uintptr               Stash;
uint8                 StashB[8]; /* bytes kept one by one (a byte may be a pointer's byte, design.md 5) */
void                  StashInt(uint32 **P)
{
    Stash = *(uintptr *)P; /* Self's value read as an integer and kept */
}
void Fire(void)
{
    ((App_t *)(Stash - 4))->Tbl[0].Fn = Evil; /* later: from the kept integer to the table */
}
void StashCount(uint32 *C)
{
    Stash = *C; /* a counter's value kept */
}
void StashBytes(uint8 *B)
{
    StashB[0] = B[0], StashB[1] = B[1], StashB[2] = B[2], StashB[3] = B[3], StashB[4] = B[4], StashB[5] = B[5],
    StashB[6] = B[6], StashB[7] = B[7]; /* the bytes of a pointer read one by one and kept */
}
/* pointers read from the member and used */
void (*Got)(Wrap_t *W);
void ReadThrough(uint32 **P)
{
    uint32 *c = *P;
    Got       = ((App_t *)((char *)c - 4))->Tbl[0].Fn; /* reads the handler through the pointer read */
}
void IntToPtrHere(uint32 **P)
{
    uintptr v = *(uintptr *)P;
    ((App_t *)(v - 4))->Tbl[0].Fn = Evil; /* the integer read is a pointer again */
}
static void Hit(uint32 *c)
{
    ((App_t *)((char *)c - 4))->Tbl[0].Fn = Evil;
}
void ToHelper(uint32 **P)
{
    Hit(*P); /* to a function of this module that writes through it */
}
static void OnlyPrints(uint32 *c)
{
    CFE_EVS_SendEvent(1, 2, "counter at 0x%lx", (unsigned long)c);
}
void ToPrinter(uint32 **P)
{
    OnlyPrints(*P); /* to a function of this module that only prints it */
}
uint32 *GiveBack(uint32 **P)
{
    return *P;
}
static uint32 *Copy2;
void           LibCopy(uint32 **P)
{
    strncpy((char *)&Copy2, (const char *)P, sizeof(Copy2)); /* copied out by a C library function */
    ((App_t *)((char *)Copy2 - 4))->Tbl[0].Fn = Evil;
}
void ShowInt(uint32 **P)
{
    CFE_EVS_SendEvent(1, 2, "self 0x%lx", *(uintptr *)P); /* the pointer's bytes read as an integer, printed */
}
void ShowCount(uint32 *C)
{
    CFE_EVS_SendEvent(1, 2, "count %u", *C); /* a counter's value, printed */
}
