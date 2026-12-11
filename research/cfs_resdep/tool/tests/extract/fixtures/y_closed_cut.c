/* (y) another module for y_closed_a.c with an initializer of more constants than the scan for names written as
 * strings visits (its limit, design.md 3.12, 8): the scan is cut, the strings of the module may name any
 * definition, so every definition of the build is taken as named and the cut is counted */
typedef struct
{
    int a;
} One_t;
#define X10(e) e, e, e, e, e, e, e, e, e, e
const One_t Big[100000] = {X10(X10(X10(X10(X10({1})))))};
