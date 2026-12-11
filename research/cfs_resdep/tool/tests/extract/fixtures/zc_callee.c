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

/* byte copies of the received bytes (G1, G4): a memcpy or a structure copy moves bytes whatever their width,
 * so the halves of a pointer copied that way are bytes of it, not narrower integers */
void  *memcpy(void *dst, const void *src, unsigned long n);
uint32 KeptLo, KeptHi;
void   CopyHalves(uint32 **P)
{
    uint32 lo, hi;
    memcpy(&lo, (const uint8 *)P, 4);
    memcpy(&hi, (const uint8 *)P + 4, 4);
    KeptLo = lo;
    KeptHi = hi;
}
void CopyPair(uint32 **P)
{
    TwoWords_t t = *(const TwoWords_t *)P; /* a structure copy */
    KeptLo       = t.a;
    KeptHi       = t.b;
}
Chars8_t KeptChars;
void     KeepChars(Chars8_t s)
{
    KeptChars = s;
}
/* the received address kept in a stack object that is a union; a helper hands on its 32-bit halves (a union
 * member read after another was stored gives the stored bytes, C11 6.5.2.3) */
typedef union
{
    uint32 *P;
    uint32  W[2];
} PunU_t;
static void Halves(const PunU_t *u)
{
    KeptLo = u->W[0];
    KeptHi = u->W[1];
}
void KeepInUnion(uint32 *C)
{
    PunU_t u;
    u.P = C;
    Halves(&u);
}
/* writes 16 bytes through what it is given */
void FillOut(void *p)
{
    int i;
    for (i = 0; i < 16; ++i)
        ((uint8 *)p)[i] = 0;
}
/* a pointer-wide integer read from what it received and read back as another type through a union (G4): the
 * passes turn the union into a cast, shifts and truncations of the stored integer, which keep its bits (a
 * double as wide as a pointer, a vector of its halves, its bytes) */
typedef uint32 V2u32_t __attribute__((vector_size(8)));
double KeptD;
uint8  Kept8[8];
void   PunDouble(uint32 **P)
{
    union
    {
        uintptr w;
        double  d;
    } u;
    u.w   = *(const uintptr *)P;
    KeptD = u.d;
}
void PunHalves(uint32 **P)
{
    union
    {
        uintptr w;
        V2u32_t v;
    } u;
    u.w    = *(const uintptr *)P;
    KeptLo = u.v[0];
    KeptHi = u.v[1];
}
void PunBytes(uint32 **P)
{
    union
    {
        uintptr w;
        uint8   b[8];
    } u;
    u.w      = *(const uintptr *)P;
    Kept8[0] = u.b[0];
    Kept8[1] = u.b[1];
    Kept8[2] = u.b[2];
    Kept8[3] = u.b[3];
    Kept8[4] = u.b[4];
    Kept8[5] = u.b[5];
    Kept8[6] = u.b[6];
    Kept8[7] = u.b[7];
}
/* C's conversions: narrowed below a pointer's width, no address (G4); converted to a double as wide as a
 * pointer, the value may still be the address (kept as a pointer-wide integer) */
void ShiftHalves(uint32 **P)
{
    uintptr w = *(const uintptr *)P;
    KeptLo    = (uint32)w;
    KeptHi    = (uint32)(w >> 32);
}
void ToDouble(uint32 **P)
{
    KeptD = (double)*(const uintptr *)P;
}
