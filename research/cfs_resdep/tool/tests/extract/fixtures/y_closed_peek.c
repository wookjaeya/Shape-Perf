/* (y) another module of the build that references the table of y_closed_a.c */
extern char TBL[];
char        Peek(void)
{
    return TBL[0];
}
