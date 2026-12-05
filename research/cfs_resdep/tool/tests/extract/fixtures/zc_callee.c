/* (zc) the other module of the build for zc_base.c */
#include "cfe_stub.h"
#include "zc_types.h"

/* helpers that do nothing here; a definition the linker may replace (weak), or one that another module of
 * the build also defines (zc_strong.c), is not the code that is shown to run */
__attribute__((weak)) void UseW(uint32 *c)
{
    (void)c;
}
__attribute__((weak)) void UseC(uint32 *c)
{
    (void)c;
}
void UseS(uint32 *c)
{
    (void)c;
}
static void UseN(uint32 *c)
{
    (void)c;
}
void PeekW(uint32 **P)
{
    UseW(*P); /* the pointer read from the member goes to a weak helper */
}
void TouchW(uint32 *C)
{
    UseC(C); /* the received address goes to a weak helper */
}
void TouchS(uint32 *C)
{
    UseS(C); /* to a helper another module of the build defines too */
}
void TouchN(uint32 *C)
{
    UseN(C); /* control: a helper of this module that does nothing */
}

/* a 24-byte structure passed by value is passed in memory (byval in the IR): the arguments after it are not
 * read from where their conversions say, so %ln would take the printed address */
struct S3
{
    long a, b, c;
};
void ShowByval(uint32 *C)
{
    struct S3 s = {1, 2, 3};
    CFE_EVS_SendEvent(1, 2, "abc%ln%lx", s, (unsigned long)C);
}
/* control: a 16-byte structure passed in two registers before the printed address */
struct S2
{
    long a, b;
};
void ShowPair(uint32 *C)
{
    struct S2 s = {1, 2};
    CFE_EVS_SendEvent(1, 2, "%lx%lx%lx", s, (unsigned long)C);
}
uintptr Stash; /* a global of this module that the other module writes */
uint16 *Somewhere16; /* pointers whose values the other module does not see */
uint8  *Somewhere8;

/* values read from the received bytes that are not pointers, kept (G4, design.md 5) */
uintptr KeptWide;
uint16  KeptHalf;
uint32  KeptWord;
void    KeepWide(uintptr *W)
{
    KeptWide = *W; /* an integer as wide as a pointer: may be an address */
}
void KeepHalf(uint16 *H)
{
    KeptHalf = *H; /* narrower than a pointer: no address by C's type rule */
}
void KeepUnionWord(uint32 *W)
{
    KeptWord = *W; /* narrower, but a union member over a pointer may give a pointer's bytes */
}
