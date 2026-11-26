import discord
from discord .ext import commands
import os
from core import Cog ,Bot ,Context
from utils .Tools import *

class Games (Cog ):

    def __init__ (self ,client :Bot ):
        self .client =client
