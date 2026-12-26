import discord
from discord .ext import commands
from discord import app_commands ,Webhook
from discord .ui import View ,Select ,Button ,Modal ,TextInput
import aiosqlite
import asyncio
import ast
import operator
import re
import math
import logging
import json
import aiohttp
from datetime import datetime ,timedelta
from typing import Optional ,Dict ,Any ,List ,Tuple
from fractions import Fraction
from utils.emojis import E
from core.v2 import V2

logging .basicConfig (level =logging .INFO )
logger =logging .getLogger (__name__ )

LANGUAGES ={
'en':{
'count_accepted':'Count Accepted',
'wrong_count':'Wrong Count',
'same_user':'Same User',
'cannot_count_twice':'You cannot count twice in a row!',
'expected_but_got':'Expected **{expected}** but got **{attempted}**',
'reset':'Reset',
'count_reset':'Count has been reset to 0!',
'continue':'Continue',
'next_count_should_be':'Next count should be **{expected}**',
'leaderboard':'Counting Leaderboard',
'global_leaderboard':'Global Counting Leaderboard',
'counting_enabled':'Counting Enabled',
'counting_disabled':'Counting Disabled',
'channel_set':'Channel Set'
},
'es':{
'count_accepted':'Conteo Aceptado',
'wrong_count':'Conteo Incorrecto',
'same_user':'Mismo Usuario',
'cannot_count_twice':'¡No puedes contar dos veces seguidas!',
'expected_but_got':'Esperado **{expected}** pero obtuviste **{attempted}**',
'reset':'Reiniciar',
'count_reset':'¡El conteo ha sido reiniciado a 0!',
'continue':'Continuar',
'next_count_should_be':'El próximo conteo debería ser **{expected}**',
'leaderboard':'Tabla de Clasificación',
'global_leaderboard':'Tabla de Clasificación Global',
'counting_enabled':'Conteo Habilitado',
'counting_disabled':'Conteo Deshabilitado',
'channel_set':'Canal Configurado'
},
'fr':{
'count_accepted':'Comptage Accepté',
'wrong_count':'Mauvais Comptage',
'same_user':'Même Utilisateur',
'cannot_count_twice':'Vous ne pouvez pas compter deux fois de suite!',
'expected_but_got':'Attendu **{expected}** mais obtenu **{attempted}**',
'reset':'Réinitialiser',
'count_reset':'Le comptage a été réinitialisé à 0!',
'continue':'Continuer',
'next_count_should_be':'Le prochain comptage devrait être **{expected}**',
'leaderboard':'Classement',
'global_leaderboard':'Classement Global',
'counting_enabled':'Comptage Activé',
'counting_disabled':'Comptage Désactivé',
'channel_set':'Canal Défini'
},
'hi':{
'count_accepted':'गिनती स्वीकार',
'wrong_count':'गलत गिनती',
'same_user':'वही उपयोगकर्ता',
'cannot_count_twice':'आप लगातार दो बार गिनती नहीं कर सकते!',
'expected_but_got':'अपेक्षित **{expected}** लेकिन मिला **{attempted}**',
'reset':'रीसेट',
'count_reset':'गिनती 0 पर रीसेट हो गई है!',
'continue':'जारी रखें',
'next_count_should_be':'अगली गिनती **{expected}** होनी चाहिए',
'leaderboard':'गिनती लीडरबोर्ड',
'global_leaderboard':'वैश्विक गिनती लीडरबोर्ड',
'counting_enabled':'गिनती सक्षम',
'counting_disabled':'गिनती अक्षम',
'channel_set':'चैनल सेट'
}
}

class AdvancedMathParser :

    """Evaluates what members type, without ever running it as code.

    Numbers, + - * / // % ^ **, brackets, roots, factorials, pi and e only. Every
    limit is checked before the calculation, so no expression can stall the bot.
    """

    MAX_LENGTH =500
    MAX_DEPTH =40
    MAX_BITS =4096
    MAX_EXPONENT =1000
    MAX_FACTORIAL =200
    MAX_RESULT =10 **15

    TOKEN =re .compile (r'(\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)|(?<![a-zA-Z])(sqrt|factorial|pi|[eE])(?![a-zA-Z])|(\*\*|//|[-+*/%()!√])',re .ASCII )

    @classmethod
    def normalize_expression (cls ,expression :str )->str :

        expression =cls .convert_unicode_digits (expression )

        expression =expression .replace ('×','*').replace ('·','*').replace ('⋅','*')

        expression =expression .replace ('÷','/').replace ('^','**').replace ('π','pi')

        return re .sub (r'\s+','',expression )

    @classmethod
    def convert_unicode_digits (cls ,text :str )->str :

        digit_mappings ={

        '०':'0','१':'1','२':'2','३':'3','४':'4',
        '५':'5','६':'6','७':'7','८':'8','९':'9',

        '٠':'0','١':'1','٢':'2','٣':'3','٤':'4',
        '٥':'5','٦':'6','٧':'7','٨':'8','٩':'9',

        '۰':'0','۱':'1','۲':'2','۳':'3','۴':'4',
        '۵':'5','۶':'6','۷':'7','۸':'8','۹':'9',

        '০':'0','১':'1','২':'2','৩':'3','৪':'4',
        '৫':'5','৬':'6','৭':'7','৮':'8','৯':'9'
        }

        for unicode_digit ,arabic_digit in digit_mappings .items ():
            text =text .replace (unicode_digit ,arabic_digit )

        return text

    @classmethod
    def safe_eval (cls ,expression :str ):
        """Return the value as a Fraction or float, or raise ValueError."""
        if len (expression )>cls .MAX_LENGTH :
            raise ValueError ("Expression is too long")
        try :
            parser =cls ()
            parser .tokens =parser ._tokenize (cls .normalize_expression (expression ))
            parser .index =0
            result =parser ._sum (0 )
            if parser .index !=len (parser .tokens ):
                raise ValueError (f"Unexpected {parser._peek()!r}")
        except (ArithmeticError ,RecursionError )as e :
            raise ValueError (f"Invalid mathematical expression: {e}")
        if abs (result )>cls .MAX_RESULT :
            raise ValueError ("Result is too large")
        return result

    @classmethod
    def _tokenize (cls ,text :str )->list :
        tokens =[]
        position =0
        while position <len (text ):
            match =cls .TOKEN .match (text ,position )
            if not match :
                raise ValueError (f"Unexpected character {text[position]!r}")
            number ,name ,symbol =match .groups ()
            tokens .append (cls ._number (number )if number else (name or symbol ))
            position =match .end ()
        if not tokens :
            raise ValueError ("Empty expression")
        return tokens

    @classmethod
    def _number (cls ,text :str )->Fraction :
        digits ,_ ,exponent =text .lower ().partition ('e')
        if len (digits )>1 and digits .isdigit ()and digits [0 ]=='0':
            raise ValueError ("Leading zeros are not a number")
        if len (exponent )>5 :
            raise ValueError ("Exponent is too large")
        value =Fraction (digits )
        return cls ._check (value *cls ._power (Fraction (10 ),Fraction (int (exponent ))))if exponent else cls ._check (value )

    @classmethod
    def _check (cls ,value ):
        """Reject anything too big to keep calculating with."""
        if isinstance (value ,Fraction ):
            if max (value .numerator .bit_length (),value .denominator .bit_length ())>cls .MAX_BITS :
                raise ValueError ("Number is too large")
        elif not isinstance (value ,float )or not math .isfinite (value ):
            raise ValueError ("Not a real number")
        return value

    @classmethod
    def _power (cls ,base ,exponent ):
        if abs (exponent )>cls .MAX_EXPONENT :
            raise ValueError ("Exponent is too large")
        if isinstance (base ,Fraction )and isinstance (exponent ,Fraction )and exponent .denominator ==1 :
            size =max (base .numerator .bit_length (),base .denominator .bit_length ())
            if size *abs (exponent .numerator )>cls .MAX_BITS :
                raise ValueError ("Power is too large")
            return cls ._check (base **exponent .numerator )
        return cls ._check (float (base )**float (exponent ))

    @classmethod
    def _sqrt (cls ,value ):
        if value <0 :
            raise ValueError ("Square root of a negative number")
        if isinstance (value ,Fraction ):
            top ,bottom =math .isqrt (value .numerator ),math .isqrt (value .denominator )
            if top *top ==value .numerator and bottom *bottom ==value .denominator :
                return Fraction (top ,bottom )
        return cls ._check (math .sqrt (value ))

    @classmethod
    def _factorial (cls ,value ):
        if not isinstance (value ,Fraction )or value .denominator !=1 or not 0 <=value <=cls .MAX_FACTORIAL :
            raise ValueError ("Factorial is out of range")
        return Fraction (math .factorial (value .numerator ))

    def _peek (self ):
        return self .tokens [self .index ]if self .index <len (self .tokens )else None

    def _take (self ,*expected ):
        token =self ._peek ()
        if isinstance (token ,str )and token in expected :
            self .index +=1
            return token
        return None

    def _sum (self ,depth :int ):
        if depth >self .MAX_DEPTH :
            raise ValueError ("Too many nested brackets")
        value =self ._product (depth )
        while action :=self ._take ('+','-'):
            right =self ._product (depth )
            value =self ._check (value +right if action =='+'else value -right )
        return value

    def _product (self ,depth :int ):
        value =self ._signed (depth )
        while True :
            action =self ._take ('*','/','//','%')
            if not action :
                following =self ._peek ()
                # "2(3)", "2pi" and "2√9" multiply
                if not (isinstance (following ,str )and following in ('(','√','sqrt','factorial','pi','e','E')):
                    return value
            right =self ._signed (depth )
            if action =='/':
                value =value /right
            elif action =='//':
                value =value //right
            elif action =='%':
                value =value %right
            else :
                value =value *right
            value =self ._check (Fraction (value )if isinstance (value ,int )else value )

    def _signed (self ,depth :int ):
        negative =False
        while sign :=self ._take ('+','-'):
            negative ^=sign =='-'
        value =self ._raised (depth )
        return -value if negative else value

    def _raised (self ,depth :int ):
        if depth >self .MAX_DEPTH :
            raise ValueError ("Too many nested powers")
        value =self ._atom (depth )
        if self ._take ('!'):
            value =self ._factorial (value )
        if self ._take ('**'):
            negative =False
            while sign :=self ._take ('+','-'):
                negative ^=sign =='-'
            exponent =self ._raised (depth +1 )
            value =self ._power (value ,-exponent if negative else exponent )
        return value

    def _atom (self ,depth :int ):
        token =self ._peek ()
        if token is None :
            raise ValueError ("Expression ends too early")
        self .index +=1
        if isinstance (token ,Fraction ):
            return token
        if token =='pi':
            return math .pi
        if token in ('e','E'):
            return math .e
        if token =='(':
            value =self ._sum (depth +1 )
            if not self ._take (')'):
                raise ValueError ("Missing closing bracket")
            return value
        if token =='√':
            if depth >self .MAX_DEPTH :
                raise ValueError ("Too many nested roots")
            return self ._sqrt (self ._atom (depth +1 ))
        if token in ('sqrt','factorial')and self ._peek ()=='(':
            value =self ._atom (depth +1 )
            return self ._sqrt (value )if token =='sqrt'else self ._factorial (value )
        raise ValueError (f"Unexpected {token!r}")

class CountingConfigModal (Modal ):

    def __init__ (self ,bot ,guild_id :int ,current_settings :Dict [str ,Any ]):
        super ().__init__ (title ="Counting Configuration")
        self .bot =bot
        self .guild_id =guild_id
        self .current_settings =current_settings

        self .reset_on_fail =TextInput (
        label ="Reset on Fail (true/false)",
        placeholder ="Enter 'true' or 'false'",
        default =str (bool (current_settings .get ('reset_on_fail',True ))).lower (),
        max_length =5
        )

        self .enforce_alternating =TextInput (
        label ="Enforce Alternating Users (true/false)",
        placeholder ="Enter 'true' or 'false'",
        default =str (bool (current_settings .get ('enforce_alternating',True ))).lower (),
        max_length =5
        )

        self .language =TextInput (
        label ="Language (en/es/fr/hi)",
        placeholder ="Enter language code",
        default =current_settings .get ('language','en'),
        max_length =2
        )

        self .add_item (self .reset_on_fail )
        self .add_item (self .enforce_alternating )
        self .add_item (self .language )

    async def on_submit (self ,interaction :discord .Interaction ):
        try :
            enabled_words =('true','1','yes','on')
            reset_val =self .reset_on_fail .value .strip ().lower ()in enabled_words
            alternating_val =self .enforce_alternating .value .strip ().lower ()in enabled_words
            lang =self .language .value if self .language .value in ['en','es','fr','hi']else 'en'

            async with aiosqlite .connect ("db/counting.db")as db :
                await db .execute ("""
                INSERT INTO guild_settings
                (guild_id, reset_on_fail, enforce_alternating, language)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (guild_id) DO UPDATE SET reset_on_fail = excluded.reset_on_fail,
                enforce_alternating = excluded.enforce_alternating, language = excluded.language
                """,(self .guild_id ,reset_val ,alternating_val ,lang ))
                await db .commit ()

            cog =self .bot .get_cog ("Counting")
            if cog :
                cog .clear_cache (self .guild_id )

            await interaction .response .send_message (view=V2.simple(f"{E.VERIFIED} **Configuration Updated**\nSettings updated successfully!"),ephemeral =True )

        except Exception as e :
            await interaction .response .send_message (view=V2.simple(f"Error updating configuration: {e}"),ephemeral =True )

class GlobalLeaderboardView (discord .ui .LayoutView ):

    def __init__ (self ,leaderboard_data :List [Tuple ],page_size :int =10 ):
        super ().__init__ (timeout =300 )
        self .leaderboard_data =leaderboard_data
        self .page_size =page_size
        self .current_page =0
        self .total_pages =(len (leaderboard_data )+page_size -1 )//page_size

        self .container =discord .ui .Container (accent_color =None )
        self .update_container ()
        self .add_item (self .container )

    def update_container (self ):
        self .container .clear_items ()

        self .container .add_item (discord .ui .TextDisplay ("# 🌍 Global Counting Leaderboard"))
        self .container .add_item (discord .ui .Separator ())
        self .container .add_item (discord .ui .TextDisplay ("Top counters across all servers"))
        self .container .add_item (discord .ui .Separator ())

        start_idx =self .current_page *self .page_size
        end_idx =min (start_idx +self .page_size ,len (self .leaderboard_data ))

        leaderboard_text =""
        for i in range (start_idx ,end_idx ):
            user_id ,count ,guild_count =self .leaderboard_data [i ]
            rank =i +1
            medal ="🥇"if rank ==1 else "🥈"if rank ==2 else "🥉"if rank ==3 else f"#{rank}"
            leaderboard_text +=f"{medal} <@{user_id}> - **{count}** total counts ({guild_count} servers)\n"

        self .container .add_item (discord .ui .TextDisplay (leaderboard_text or "No global counting data available."))
        self .container .add_item (discord .ui .Separator ())
        self .container .add_item (discord .ui .TextDisplay (f"**Page {self.current_page + 1}/{self.total_pages}**"))

        if self .total_pages >1 :
            self .container .add_item (discord .ui .Separator ())
            self .add_page_selector ()

    def add_page_selector (self ):
        options =[]
        for i in range (min (self .total_pages ,25 )):
            start_rank =i *self .page_size +1
            end_rank =min ((i +1 )*self .page_size ,len (self .leaderboard_data ))
            options .append (
            discord .SelectOption (
            label =f"Page {i + 1}",
            description =f"Global ranks {start_rank}-{end_rank}",
            value =str (i )
            )
            )

        select =Select (placeholder ="Choose a page",options =options )
        select .callback =self .page_callback
        select_row =discord .ui .ActionRow (select )
        self .container .add_item (select_row )

    async def page_callback (self ,interaction :discord .Interaction ):
        self .current_page =int (interaction .data .get ('values',[])[0 ])
        self .update_container ()
        await interaction .response .edit_message (view =self )

class Counting (commands .Cog ):

    def __init__ (self ,bot ):
        self .bot =bot
        self .math_parser =AdvancedMathParser ()
        self .rate_limiter ={}
        self .webhooks ={}
        self .settings_cache ={}
        self .counting_cache ={}
        self .cache_version =0
        self .count_locks ={}
        self .send_locks ={}
        self .last_accepted ={}
        self .bot .loop .create_task (self ._create_tables ())
        pass

    def clear_cache (self ,guild_id :int ):
        """Forget what is cached for a guild. Call after every write to its settings."""
        self .cache_version +=1
        self .settings_cache .pop (guild_id ,None )
        self .counting_cache .pop (guild_id ,None )

    def count_lock (self ,guild_id :int )->asyncio .Lock :
        """Held while a guild's count is read and changed, never during a Discord request."""
        return self .count_locks .setdefault (guild_id ,asyncio .Lock ())

    async def _create_tables (self ):
        try :
            async with aiosqlite .connect ("db/counting.db")as db :

                await db .execute ("""
                CREATE TABLE IF NOT EXISTS counting (
                    guild_id INTEGER PRIMARY KEY,
                    current_count INTEGER DEFAULT 0,
                    last_user_id INTEGER,
                    channel_id INTEGER
                )
                """)

                await db .execute ("""
                CREATE TABLE IF NOT EXISTS count_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER,
                    user_id INTEGER,
                    expression TEXT,
                    result INTEGER,
                    timestamp TEXT
                )
                """)

                await db .execute ("""
                CREATE TABLE IF NOT EXISTS guild_settings (
                    guild_id INTEGER PRIMARY KEY,
                    reset_on_fail BOOLEAN DEFAULT TRUE,
                    enforce_alternating BOOLEAN DEFAULT TRUE,
                    language TEXT DEFAULT 'en',
                    counting_enabled BOOLEAN DEFAULT TRUE
                )
                """)

                await db .execute ("""
                CREATE TABLE IF NOT EXISTS user_stats (
                    guild_id INTEGER,
                    user_id INTEGER,
                    total_counts INTEGER DEFAULT 0,
                    highest_count INTEGER DEFAULT 0,
                    last_count_time TEXT,
                    PRIMARY KEY (guild_id, user_id)
                )
                """)

                await db .commit ()
                pass
        except Exception as e :
            logger .error (f"Error creating counting tables: {e}")

    async def get_text (self ,guild_id :int ,key :str ,**kwargs )->str :
        settings =await self .get_guild_settings (guild_id )
        lang =settings .get ('language','en')
        text =LANGUAGES .get (lang ,LANGUAGES ['en']).get (key ,key )
        return text .format (**kwargs )if kwargs else text

    async def get_user_stats (self ,guild_id :int ,user_id :int )->Dict [str ,Any ]:
        try :
            async with aiosqlite .connect ("db/counting.db")as db :
                async with db .execute ("""
                SELECT total_counts, highest_count
                FROM user_stats WHERE guild_id = ? AND user_id = ?
                """,(guild_id ,user_id ))as cursor :
                    row =await cursor .fetchone ()
                    if row :
                        return {
                        'total_counts':row [0 ],
                        'highest_count':row [1 ]
                        }
                    return {
                    'total_counts':0 ,
                    'highest_count':0
                    }
        except Exception as e :
            logger .error (f"Error getting user stats: {e}")
            return {}

    async def update_user_stats (self ,guild_id :int ,user_id :int ,count :int ):
        try :
            async with aiosqlite .connect ("db/counting.db")as db :
                await db .execute ("""
                INSERT INTO user_stats
                (guild_id, user_id, total_counts, highest_count, last_count_time)
                VALUES (?, ?, 1, ?, ?)
                ON CONFLICT (guild_id, user_id) DO UPDATE SET
                total_counts = total_counts + 1,
                highest_count = MAX(highest_count, excluded.highest_count),
                last_count_time = excluded.last_count_time
                """,(guild_id ,user_id ,count ,datetime .now ().isoformat ()))
                await db .commit ()
        except Exception as e :
            logger .error (f"Error updating user stats: {e}")

    async def get_or_create_webhook (self ,channel ):
        try :
            if channel .id in self .webhooks :
                return self .webhooks [channel .id ]

            webhooks =await channel .webhooks ()
            for webhook in webhooks :
                if webhook .name =="Counting Bot":
                    self .webhooks [channel .id ]=webhook
                    return webhook

            webhook =await channel .create_webhook (name ="Counting Bot")
            self .webhooks [channel .id ]=webhook
            return webhook
        except Exception as e :
            logger .error (f"Error creating webhook: {e}")
            return None

    async def send_count (self ,message ,result :int ):
        """Post an accepted number, through the webhook when there is one."""
        for attempt in range (2 ):
            webhook =await self .get_or_create_webhook (message .channel )
            if not webhook :
                break
            try :
                return await webhook .send (
                content =str (result ),
                username =message .author .display_name ,
                avatar_url =message .author .display_avatar .url ,
                wait =True
                )
            except discord .NotFound :
                # Somebody deleted the webhook: forget it and make a new one.
                self .webhooks .pop (message .channel .id ,None )
            except Exception as e :
                logger .error (f"Webhook send error: {e}")
                break
        return await message .channel .send (view=V2.simple(f"**{result}** - {message.author.mention}"))

    @commands .Cog .listener ()
    async def on_message (self ,message ):
        if message .author .bot or not message .guild :
            return

        guild_id =message .guild .id
        if guild_id in self .counting_cache :
            counting_data =self .counting_cache [guild_id ]
            if not counting_data or counting_data ['channel_id']!=message .channel .id :
                return

        if message .attachments or message .embeds :
            return

        content =message .content .strip ()
        if not content or len (content )>500 :
            return

        text_patterns =[
        r'^[a-zA-Z]+\s+[a-zA-Z]+',
        r'\b(hello|hi|hey|lol|lmao|omg|wtf|brb|ok|okay|yes|no|yeah|nah|nice|good|bad|cool|wow|damn|what|why|how|when|where|who|the|and|or|but|if|then|else|this|that|these|those|here|there|now|later|today|tomorrow|yesterday)\b',
        r'[.!?]{2,}',
        r'@\w+',
        r'<[:#@&][!&]?\d+>',
        r'https?://',
        r':\w+:',
        ]

        content_lower =content .lower ()
        for pattern in text_patterns :
            if re .search (pattern ,content_lower ,re .IGNORECASE ):
                return

        if re .match (r'^[a-zA-Z\s]+$',content )and not any (char in content .lower ()for char in ['pi','e','i','x']):
            return

        try :

            result =self .math_parser .safe_eval (content )

            nearest =round (result )
            invalid =nearest <0 or abs (result -nearest )>1e-10
            result =nearest
            now =datetime .now ()
            outcome ='accepted'

            # Decide and save under the lock, before any Discord request, so that
            # the next number is always checked against this one.
            async with self .count_lock (guild_id ):
                counting_data =await self .get_counting_data (guild_id )
                settings =await self .get_guild_settings (guild_id )

                if not settings .get ('counting_enabled',True ):
                    return

                if not counting_data or counting_data ['channel_id']!=message .channel .id :
                    return

                expected_count =counting_data ['current_count']+1
                user_key =f"{guild_id}_{message.author.id}"

                if invalid :
                    outcome ='invalid'
                elif result !=expected_count :
                    accepted =self .last_accepted .get (guild_id )
                    if accepted and accepted [0 ]==result ==counting_data ['current_count']and (now -accepted [1 ]).total_seconds ()<2 :
                        # Two members typed the same correct number at once.
                        outcome ='too_fast'
                    else :
                        outcome ='wrong'
                        if settings ['reset_on_fail']:
                            await self .reset_counting (guild_id )
                elif user_key in self .rate_limiter and (now -self .rate_limiter [user_key ]).total_seconds ()<1 :
                    outcome ='too_fast'
                else :
                    self .rate_limiter [user_key ]=now
                    if settings ['enforce_alternating']and counting_data ['last_user_id']==message .author .id :
                        outcome ='same_user'
                    else :
                        self .last_accepted [guild_id ]=(result ,now )
                        await self .update_counting_data (guild_id ,result ,message .author .id ,message .channel .id )

            if outcome =='invalid':
                await message .add_reaction (E.ERROR)
                return

            if outcome =='too_fast':
                await message .add_reaction ("⏰")
                return

            if outcome =='wrong':
                await self .handle_wrong_count (message ,guild_id ,result ,expected_count ,settings )
                return

            if outcome =='same_user':
                view =discord .ui .LayoutView ()
                container =discord .ui .Container (accent_color =None )
                container .add_item (discord .ui .TextDisplay (f"# {E.ERROR} Same User"))
                container .add_item (discord .ui .Separator ())
                container .add_item (discord .ui .TextDisplay (await self .get_text (guild_id ,'cannot_count_twice')))
                view .add_item (container )
                try :
                    await message .delete ()
                except :
                    pass
                msg =await message .channel .send (view =view )
                await asyncio .sleep (5 )
                try :
                    await msg .delete ()
                except :
                    pass
                return

            # Numbers are posted one at a time so they appear in counting order.
            sent =None
            async with self .send_locks .setdefault (guild_id ,asyncio .Lock ()):
                try :
                    await message .delete ()
                except :
                    pass

                try :
                    sent =await self .send_count (message ,result )
                except discord .HTTPException as e :
                    logger .error (f"Could not post count in guild {guild_id}: {e}")

            await self .log_count (guild_id ,message .author .id ,content ,result )

            await self .update_user_stats (guild_id ,message .author .id ,result )

            if sent and result >0 :
                milestone ="🎆"if result %1000 ==0 else "🎉"if result %100 ==0 else "🎊"if result %50 ==0 else None
                if milestone :
                    await message .channel .get_partial_message (sent .id ).add_reaction (milestone )

            logger .info (f"Valid count {result} by {message.author} in guild {guild_id}")

        except ValueError :
            return
        except Exception as e :
            logger .error (f"Error processing count in guild {guild_id}: {e}")

    async def get_counting_data (self ,guild_id :int )->Optional [Dict [str ,Any ]]:
        if guild_id in self .counting_cache :
            return self .counting_cache [guild_id ]
        version =self .cache_version
        try :
            async with aiosqlite .connect ("db/counting.db")as db :
                async with db .execute ("""
                SELECT current_count, last_user_id, channel_id
                FROM counting WHERE guild_id = ?
                """,(guild_id ,))as cursor :
                    row =await cursor .fetchone ()
                    data =None
                    if row :
                        data ={
                        'current_count':row [0 ],
                        'last_user_id':row [1 ],
                        'channel_id':row [2 ]
                        }
                    if version ==self .cache_version :
                        self .counting_cache [guild_id ]=data
                    return data
        except Exception as e :
            logger .error (f"Error getting counting data for guild {guild_id}: {e}")
            return None

    async def get_guild_settings (self ,guild_id :int )->Dict [str ,Any ]:
        if guild_id in self .settings_cache :
            return self .settings_cache [guild_id ]
        version =self .cache_version
        try :
            async with aiosqlite .connect ("db/counting.db")as db :
                async with db .execute ("""
                SELECT reset_on_fail, enforce_alternating, language, counting_enabled
                FROM guild_settings WHERE guild_id = ?
                """,(guild_id ,))as cursor :
                    row =await cursor .fetchone ()
                    settings ={
                    'reset_on_fail':True ,
                    'enforce_alternating':True ,
                    'language':'en',
                    'counting_enabled':True
                    }
                    if row :
                        settings ={
                        'reset_on_fail':row [0 ],
                        'enforce_alternating':row [1 ],
                        'language':row [2 ]or 'en',
                        'counting_enabled':row [3 ]if row [3 ]is not None else True
                        }
                    if version ==self .cache_version :
                        self .settings_cache [guild_id ]=settings
                    return settings
        except Exception as e :
            logger .error (f"Error getting guild settings for guild {guild_id}: {e}")
            return {
            'reset_on_fail':True ,
            'enforce_alternating':True ,
            'language':'en',
            'counting_enabled':True
            }

    async def update_counting_data (self ,guild_id :int ,count :int ,user_id :int ,channel_id :int ):
        self .cache_version +=1
        self .counting_cache [guild_id ]={'current_count':count ,'last_user_id':user_id ,'channel_id':channel_id }
        try :
            async with aiosqlite .connect ("db/counting.db")as db :
                await db .execute ("""
                INSERT OR REPLACE INTO counting (guild_id, current_count, last_user_id, channel_id)
                VALUES (?, ?, ?, ?)
                """,(guild_id ,count ,user_id ,channel_id ))
                await db .commit ()
        except Exception as e :
            logger .error (f"Error updating counting data for guild {guild_id}: {e}")

    async def log_count (self ,guild_id :int ,user_id :int ,expression :str ,result :int ):
        try :
            async with aiosqlite .connect ("db/counting.db")as db :
                await db .execute ("""
                INSERT INTO count_logs (guild_id, user_id, expression, result, timestamp)
                VALUES (?, ?, ?, ?, ?)
                """,(guild_id ,user_id ,expression ,result ,datetime .now ().isoformat ()))
                await db .commit ()
        except Exception as e :
            logger .error (f"Error logging count for guild {guild_id}: {e}")

    async def reset_counting (self ,guild_id :int ):
        self .cache_version +=1
        cached =self .counting_cache .pop (guild_id ,None )
        if cached :
            self .counting_cache [guild_id ]={**cached ,'current_count':0 ,'last_user_id':None }
        try :
            async with aiosqlite .connect ("db/counting.db")as db :
                await db .execute ("""
                UPDATE counting SET current_count = 0, last_user_id = NULL
                WHERE guild_id = ?
                """,(guild_id ,))
                await db .commit ()
        except Exception as e :
            logger .error (f"Error resetting counting for guild {guild_id}: {e}")

    async def reset_guild_database (self ,guild_id :int ):
        try :
            async with aiosqlite .connect ("db/counting.db")as db :

                await db .execute ("DELETE FROM counting WHERE guild_id = ?",(guild_id ,))
                await db .execute ("DELETE FROM count_logs WHERE guild_id = ?",(guild_id ,))
                await db .execute ("DELETE FROM user_stats WHERE guild_id = ?",(guild_id ,))
                await db .execute ("DELETE FROM guild_settings WHERE guild_id = ?",(guild_id ,))
                await db .commit ()
            self .clear_cache (guild_id )
        except Exception as e :
            logger .error (f"Error resetting guild database for guild {guild_id}: {e}")

    async def handle_wrong_count (self ,message ,guild_id :int ,attempted :int ,expected :int ,settings :Dict [str ,Any ]):
        """Announce a wrong number. The count itself was already reset if needed."""

        view =discord .ui .LayoutView ()
        container =discord .ui .Container (accent_color =None )

        container .add_item (discord .ui .TextDisplay (f"# {E.ERROR} {await self.get_text(guild_id, 'wrong_count')}"))
        container .add_item (discord .ui .Separator ())
        container .add_item (discord .ui .TextDisplay (await self .get_text (guild_id ,'expected_but_got',expected =expected ,attempted =attempted )))

        if settings ['reset_on_fail']:
            container .add_item (discord .ui .Separator ())
            container .add_item (discord .ui .TextDisplay (f"**{await self.get_text(guild_id, 'reset')}**"))
            container .add_item (discord .ui .TextDisplay (await self .get_text (guild_id ,'count_reset')))
        else :
            container .add_item (discord .ui .Separator ())
            container .add_item (discord .ui .TextDisplay (f"**{await self.get_text(guild_id, 'continue')}**"))
            container .add_item (discord .ui .TextDisplay (await self .get_text (guild_id ,'next_count_should_be',expected =expected )))

        view .add_item (container )

        try :
            await message .delete ()
        except :
            pass

        msg =await message .channel .send (view =view )
        await asyncio .sleep (10 )
        try :
            await msg .delete ()
        except :
            pass

    @commands .hybrid_group (name ="counting",description ="Counting commands and management")
    async def counting_group (self ,ctx ):
        if ctx .invoked_subcommand is None :
            await ctx .send_help (ctx .command )

    @counting_group .command (name ="config",description ="Configure counting settings")
    @commands .has_permissions (administrator =True )
    async def counting_config (self ,ctx ):
        current_settings =await self .get_guild_settings (ctx .guild .id )
        counting_data =await self .get_counting_data (ctx .guild .id )

        view =discord .ui .LayoutView (timeout =300 )
        container =discord .ui .Container (accent_color =None )

        container .add_item (discord .ui .TextDisplay ("# ⚙️ Counting Configuration"))
        container .add_item (discord .ui .Separator ())
        container .add_item (discord .ui .TextDisplay ("Configure your server's counting settings"))
        container .add_item (discord .ui .Separator ())

        if counting_data :
            current_channel =f"<#{counting_data['channel_id']}>"if counting_data ['channel_id']else "None"
            container .add_item (discord .ui .TextDisplay (f"**Current Channel:** {current_channel}"))
            container .add_item (discord .ui .TextDisplay (f"**Current Count:** {counting_data['current_count']}"))

        container .add_item (discord .ui .TextDisplay (f"**Language:** {current_settings.get('language', 'en').upper()}"))
        container .add_item (discord .ui .Separator ())

        if ctx .guild .text_channels :
            async def channel_callback (interaction :discord .Interaction ):
                try :
                    if interaction .user .id !=ctx .author .id :
                        await interaction .response .send_message (view=V2.simple("Only the command author can configure this."),ephemeral =True )
                        return

                    selected_values =interaction .data .get ('values',[])
                    if not selected_values :
                        await interaction .response .send_message (view=V2.simple("No channel selected."),ephemeral =True )
                        return

                    channel_id =int (selected_values [0 ])
                    async with self .count_lock (ctx .guild .id ):
                        latest =await self .get_counting_data (ctx .guild .id )
                        await self .update_counting_data (ctx .guild .id ,latest ['current_count']if latest else 0 ,None ,channel_id )

                    await interaction .response .send_message (view=V2.simple(f"{E.HASHTAG} **Channel Updated**\nCounting channel set to <#{channel_id}>"),ephemeral =True )
                except Exception as e :
                    await interaction .response .send_message (view=V2.simple(f"Error updating channel: {e}"),ephemeral =True )

            channel_select =discord .ui .ChannelSelect (
            placeholder ="Select counting channel",
            channel_types =[discord .ChannelType .text ],
            custom_id ="channel_select_0"
            )
            channel_select .callback =channel_callback
            container .add_item (discord .ui .ActionRow (channel_select ))

        settings_button =Button (label ="Settings",style =discord .ButtonStyle .primary ,custom_id ="settings_btn")

        async def settings_callback (interaction :discord .Interaction ):
            try :
                if interaction .user .id !=ctx .author .id :
                    await interaction .response .send_message (view=V2.simple("Only the command author can configure this."),ephemeral =True )
                    return

                latest_settings =await self .get_guild_settings (ctx .guild .id )
                modal =CountingConfigModal (self .bot ,ctx .guild .id ,latest_settings )
                await interaction .response .send_modal (modal )
            except Exception as e :
                await interaction .response .send_message (view=V2.simple(f"Error opening settings: {e}"),ephemeral =True )

        settings_button .callback =settings_callback
        button_row =discord .ui .ActionRow (settings_button )
        container .add_item (button_row )

        view .add_item (container )
        await ctx .send (view =view )

    @counting_group .command (name ="leaderboard",description ="Show server counting leaderboard")
    async def counting_leaderboard (self ,ctx ):
        try :
            async with aiosqlite .connect ("db/counting.db")as db :
                async with db .execute ("""
                SELECT user_id, total_counts FROM user_stats
                WHERE guild_id = ? AND total_counts > 0
                ORDER BY total_counts DESC
                LIMIT 25
                """,(ctx .guild .id ,))as cursor :
                    leaderboard_data =await cursor .fetchall ()

            view =discord .ui .LayoutView ()
            container =discord .ui .Container (accent_color =None )

            container .add_item (discord .ui .TextDisplay (f"# 🏆 {ctx.guild.name} Counting Leaderboard"))
            container .add_item (discord .ui .Separator ())

            if leaderboard_data :
                leaderboard_text =""
                for i ,(user_id ,count )in enumerate (leaderboard_data ,1 ):
                    medal ="🥇"if i ==1 else "🥈"if i ==2 else "🥉"if i ==3 else f"#{i}"
                    leaderboard_text +=f"{medal} <@{user_id}> - **{count}** counts\n"

                container .add_item (discord .ui .TextDisplay (leaderboard_text ))
            else :
                container .add_item (discord .ui .TextDisplay ("No counting data available yet!"))

            view .add_item (container )
            await ctx .send (view =view ,allowed_mentions =discord .AllowedMentions .none ())

        except Exception as e :
            view =discord .ui .LayoutView ()
            container =discord .ui .Container (accent_color =None )
            container .add_item (discord .ui .TextDisplay (f"Failed to fetch leaderboard: {e}"))
            view .add_item (container )
            await ctx .send (view =view )

    @counting_group .command (name ="global",description ="Show global leaderboard across all servers")
    async def counting_global (self ,ctx ):
        try :
            async with aiosqlite .connect ("db/counting.db")as db :
                async with db .execute ("""
                SELECT user_id, SUM(total_counts) as total_counts, COUNT(DISTINCT guild_id) as guild_count
                FROM user_stats
                GROUP BY user_id
                HAVING total_counts > 0
                ORDER BY total_counts DESC
                LIMIT 100
                """)as cursor :
                    leaderboard_data =await cursor .fetchall ()

            if not leaderboard_data :
                view =discord .ui .LayoutView ()
                container =discord .ui .Container (accent_color =None )
                container .add_item (discord .ui .TextDisplay (f"# 🌍 {await self.get_text(ctx.guild.id, 'global_leaderboard')}"))
                container .add_item (discord .ui .Separator ())
                container .add_item (discord .ui .TextDisplay ("No global counting data available yet!"))
                view .add_item (container )
                await ctx .send (view =view )
                return

            view =GlobalLeaderboardView (leaderboard_data )
            await ctx .send (view =view ,allowed_mentions =discord .AllowedMentions .none ())

        except Exception as e :
            view =discord .ui .LayoutView ()
            container =discord .ui .Container (accent_color =None )
            container .add_item (discord .ui .TextDisplay (f"Failed to fetch global leaderboard: {e}"))
            view .add_item (container )
            await ctx .send (view =view )

    @counting_group .command (name ="stats",description ="Show counting statistics")
    async def counting_stats (self ,ctx ,user :Optional [discord .Member ]=None ):
        target_user =user or ctx .author

        try :
            user_stats =await self .get_user_stats (ctx .guild .id ,target_user .id )

            view =discord .ui .LayoutView ()
            container =discord .ui .Container (accent_color =None )

            container .add_item (discord .ui .TextDisplay (f"# 📊 Counting Stats - {target_user.display_name}"))
            container .add_item (discord .ui .Separator ())

            gallery =discord .ui .MediaGallery ()
            gallery .add_item (media =str (target_user .display_avatar .url ))
            container .add_item (gallery )

            container .add_item (discord .ui .Separator ())
            container .add_item (discord .ui .TextDisplay (f"**Total Counts:** {user_stats['total_counts']}"))
            container .add_item (discord .ui .TextDisplay (f"**Highest Count:** {user_stats['highest_count']}"))

            view .add_item (container )
            await ctx .send (view =view )

        except Exception as e :
            view =discord .ui .LayoutView ()
            container =discord .ui .Container (accent_color =None )
            container .add_item (discord .ui .TextDisplay (f"Failed to fetch statistics: {e}"))
            view .add_item (container )
            await ctx .send (view =view )

    @counting_group .command (name ="achievements",description ="Show counting achievements")
    async def counting_achievements (self ,ctx ,user :Optional [discord .Member ]=None ):
        target_user =user or ctx .author

        try :
            user_stats =await self .get_user_stats (ctx .guild .id ,target_user .id )

            view =discord .ui .LayoutView ()
            container =discord .ui .Container (accent_color =None )

            container .add_item (discord .ui .TextDisplay (f"# 🏆 Counting Achievements - {target_user.display_name}"))
            container .add_item (discord .ui .Separator ())

            achievements =[]
            total_counts =user_stats ['total_counts']
            highest_count =user_stats ['highest_count']

            if total_counts >=10 :
                achievements .append (f"{E.VERIFIED} **Beginner Counter** - Counted 10 times")
            if total_counts >=50 :
                achievements .append (f"{E.VERIFIED} **Amateur Counter** - Counted 50 times")
            if total_counts >=100 :
                achievements .append (f"{E.VERIFIED} **Professional Counter** - Counted 100 times")
            if total_counts >=500 :
                achievements .append (f"{E.VERIFIED} **Expert Counter** - Counted 500 times")
            if total_counts >=1000 :
                achievements .append (f"{E.VERIFIED} **Master Counter** - Counted 1000 times")
            if highest_count >=100 :
                achievements .append (f"{E.VERIFIED} **Century** - Reached 100")
            if highest_count >=500 :
                achievements .append (f"{E.VERIFIED} **Half Millennium** - Reached 500")
            if highest_count >=1000 :
                achievements .append (f"{E.VERIFIED} **Millennium** - Reached 1000")

            if achievements :
                for achievement in achievements :
                    container .add_item (discord .ui .TextDisplay (achievement ))
            else :
                container .add_item (discord .ui .TextDisplay ("No achievements yet! Start counting to earn some!"))

            container .add_item (discord .ui .Separator ())
            container .add_item (discord .ui .TextDisplay (f"**Progress:** {total_counts} total counts | Highest: {highest_count}"))

            view .add_item (container )
            await ctx .send (view =view )

        except Exception as e :
            view =discord .ui .LayoutView ()
            container =discord .ui .Container (accent_color =None )
            container .add_item (discord .ui .TextDisplay (f"Failed to fetch achievements: {e}"))
            view .add_item (container )
            await ctx .send (view =view )

    @counting_group .command (name ="enable",description ="Enable counting in this server")
    @commands .has_permissions (administrator =True )
    async def counting_enable (self ,ctx ):
        try :
            async with aiosqlite .connect ("db/counting.db")as db :
                await db .execute ("""
                INSERT OR REPLACE INTO guild_settings
                (guild_id, counting_enabled, reset_on_fail, enforce_alternating, language)
                VALUES (?, ?,
                COALESCE((SELECT reset_on_fail FROM guild_settings WHERE guild_id = ?), TRUE),
                COALESCE((SELECT enforce_alternating FROM guild_settings WHERE guild_id = ?), TRUE),
                COALESCE((SELECT language FROM guild_settings WHERE guild_id = ?), 'en'))
                """,(ctx .guild .id ,True ,ctx .guild .id ,ctx .guild .id ,ctx .guild .id ))
                await db .commit ()
            self .clear_cache (ctx .guild .id )

            view =discord .ui .LayoutView ()
            container =discord .ui .Container (accent_color =None )

            container .add_item (discord .ui .TextDisplay (f"# {E.ENABLED} {await self.get_text(ctx.guild.id, 'counting_enabled')}"))
            container .add_item (discord .ui .Separator ())
            container .add_item (discord .ui .TextDisplay ("Counting has been enabled for this server!"))

            view .add_item (container )
            await ctx .send (view =view )

        except Exception as e :
            view =discord .ui .LayoutView ()
            container =discord .ui .Container (accent_color =None )
            container .add_item (discord .ui .TextDisplay (f"Failed to enable counting: {e}"))
            view .add_item (container )
            await ctx .send (view =view )

    @counting_group .command (name ="disable",description ="Disable counting in this server")
    @commands .has_permissions (administrator =True )
    async def counting_disable (self ,ctx ):
        try :

            async with self .count_lock (ctx .guild .id ):
                await self .reset_guild_database (ctx .guild .id )

            view =discord .ui .LayoutView ()
            container =discord .ui .Container (accent_color =None )

            container .add_item (discord .ui .TextDisplay (f"# {E.DISABLED} {await self.get_text(ctx.guild.id, 'counting_disabled')}"))
            container .add_item (discord .ui .Separator ())
            container .add_item (discord .ui .TextDisplay ("Counting has been disabled and all data has been reset for this server!"))

            view .add_item (container )
            await ctx .send (view =view )

        except Exception as e :
            view =discord .ui .LayoutView ()
            container =discord .ui .Container (accent_color =None )
            container .add_item (discord .ui .TextDisplay (f"Failed to disable counting: {e}"))
            view .add_item (container )
            await ctx .send (view =view )

    @counting_group .command (name ="channel",description ="Set the counting channel")
    @commands .has_permissions (administrator =True )
    async def counting_channel (self ,ctx ,channel :discord .TextChannel =None ):
        try :
            if not channel :
                channel =ctx .channel

            async with self .count_lock (ctx .guild .id ):
                counting_data =await self .get_counting_data (ctx .guild .id )
                current_count =counting_data ['current_count']if counting_data else 0

                await self .update_counting_data (ctx .guild .id ,current_count ,None ,channel .id )

            view =discord .ui .LayoutView ()
            container =discord .ui .Container (accent_color =None )

            container .add_item (discord .ui .TextDisplay (f"# {E.VERIFIED} {await self.get_text(ctx.guild.id, 'channel_set')}"))
            container .add_item (discord .ui .Separator ())
            container .add_item (discord .ui .TextDisplay (f"Counting channel set to {channel.mention}!"))

            view .add_item (container )
            await ctx .send (view =view )

        except Exception as e :
            view =discord .ui .LayoutView ()
            container =discord .ui .Container (accent_color =None )
            container .add_item (discord .ui .TextDisplay (f"Failed to set counting channel: {e}"))
            view .add_item (container )
            await ctx .send (view =view )

    @counting_group .command (name ="reset",description ="Reset the counting to 0")
    @commands .has_permissions (administrator =True )
    async def counting_reset_cmd (self ,ctx ):
        try :
            async with self .count_lock (ctx .guild .id ):
                await self .reset_counting (ctx .guild .id )

            view =discord .ui .LayoutView ()
            container =discord .ui .Container (accent_color =None )

            container .add_item (discord .ui .TextDisplay (f"# 🔄 {await self.get_text(ctx.guild.id, 'reset')}"))
            container .add_item (discord .ui .Separator ())
            container .add_item (discord .ui .TextDisplay (await self .get_text (ctx .guild .id ,'count_reset')))

            view .add_item (container )
            await ctx .send (view =view )

        except Exception as e :
            view =discord .ui .LayoutView ()
            container =discord .ui .Container (accent_color =None )
            container .add_item (discord .ui .TextDisplay (f"Failed to reset counting: {e}"))
            view .add_item (container )
            await ctx .send (view =view )

    @counting_group .command (name ="info",description ="Show current counting information")
    async def counting_info (self ,ctx ):
        try :
            counting_data =await self .get_counting_data (ctx .guild .id )
            settings =await self .get_guild_settings (ctx .guild .id )

            view =discord .ui .LayoutView ()
            container =discord .ui .Container (accent_color =None )

            container .add_item (discord .ui .TextDisplay ("# ℹ️ Counting Information"))
            container .add_item (discord .ui .Separator ())

            if counting_data :
                container .add_item (discord .ui .TextDisplay (f"**Current Count:** {counting_data['current_count']}"))
                channel_display =f"<#{counting_data['channel_id']}>"if counting_data ['channel_id']else "None"
                container .add_item (discord .ui .TextDisplay (f"**Channel:** {channel_display}"))
                if counting_data ['last_user_id']:
                    container .add_item (discord .ui .TextDisplay (f"**Last Counter:** <@{counting_data['last_user_id']}>"))

                next_count =counting_data ['current_count']+1
                container .add_item (discord .ui .TextDisplay (f"**Next Number:** {next_count}"))
            else :
                container .add_item (discord .ui .TextDisplay ("Counting not set up yet! Use `/counting config` to get started."))

            container .add_item (discord .ui .Separator ())
            reset_icon =E.ENABLED if settings ['reset_on_fail']else E.DISABLED
            alt_icon =E.ENABLED if settings ['enforce_alternating']else E.DISABLED
            container .add_item (discord .ui .TextDisplay (f"**Reset on Fail:** {reset_icon}"))
            container .add_item (discord .ui .TextDisplay (f"**Alternating Users:** {alt_icon}"))

            view .add_item (container )
            await ctx .send (view =view ,allowed_mentions =discord .AllowedMentions .none ())

        except Exception as e :
            view =discord .ui .LayoutView ()
            container =discord .ui .Container (accent_color =None )
            container .add_item (discord .ui .TextDisplay (f"Failed to fetch counting info: {e}"))
            view .add_item (container )
            await ctx .send (view =view )

async def setup (bot ):
    await bot .add_cog (Counting (bot ))
