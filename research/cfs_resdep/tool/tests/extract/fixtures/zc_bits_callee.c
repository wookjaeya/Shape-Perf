/* (zc) another module of the build for zc_close.c (133, 134): functions that read a value from the member they
 * receive and keep it in a global of their own */
#include "cfe_stub.h"
#include "zc_types.h"

typedef struct
{
    uint8 c0 : 8, c1 : 8;
} Chars2_t; /* bit-fields of a character type: clang reads them through a 16-bit unit */
uint16 KeptBits;
void   KeepSelfBits(uint32 **P)
{
    const Chars2_t *b = (const Chars2_t *)P; /* a variable of the structure's pointer type: its debug type */
    KeptBits          = b->c1;               /* a character read of the pointer's bytes, by C's rules */
}
void KeepSelfHalf(uint32 **P)
{
    KeptBits = *(const uint16 *)P; /* a 16-bit integer: no bytes of the pointer by C's type rule */
}
