/** French as it is typed, and not as it is printed: a straight apostrophe, or a space that could break (or none) where print has one that does not. */
export const TYPED = /\p{L}'[\p{L}\d«]|[^\u00A0][;?!»%]|[^\u00A0]:(?=\s|$)|«[^\u00A0]/u;
