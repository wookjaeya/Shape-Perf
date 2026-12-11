/* (y) another module of the build that calls the dispatcher of y_closed_a.c */
extern void Dispatch(void *W);
void        Use(void *W)
{
    Dispatch(W);
}
