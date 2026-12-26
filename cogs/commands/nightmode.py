import discord
from discord .ext import commands
from discord import ui
import aiosqlite
import os
from utils.emojis import E
from utils .Tools import *

db_folder ='db'
db_file ='anti.db'
db_path =os .path .join (db_folder ,db_file )

class Nightmode (commands .Cog ):

    def __init__ (self ,bot ):
        self .bot =bot
        self .bot .loop .create_task (self .initialize_db ())

    async def initialize_db (self ):
        from db._db import Database
        from cogs.antinuke.database_migration import ensure_schema
        await ensure_schema ()  # is_extra_owner reads the extraowners table
        self .db = Database(db_path)
        db_conn = await self .db .connect()

        async def create_table():
            await db_conn.execute('''
                CREATE TABLE IF NOT EXISTS Nightmode (
                    guildId TEXT,
                    roleId TEXT,
                    adminPermissions INTEGER
                )
            ''')
            await db_conn.commit()

        await self.db.execute_with_retries(create_table)

    async def is_extra_owner (self ,user ,guild ):
        db_conn = await self.db.ensure_connection()
        async with db_conn.execute('''
            SELECT owner_id FROM extraowners WHERE guild_id = ? AND owner_id = ?
        ''',(guild .id ,user .id ))as cursor :
            extra_owner =await cursor .fetchone ()
        return extra_owner is not None

    async def forget_role (self ,db_conn ,guild_id ,role_id ):
        await db_conn.execute ('DELETE FROM Nightmode WHERE guildId = ? AND roleId = ?',(str (guild_id ),str (role_id )))
        await db_conn.commit ()

    def failed_note (self ,roles ,text ):
        if not roles :
            return ""
        names =", ".join (role .mention for role in roles [:10 ])+(f" and {len(roles) - 10} more"if len (roles )>10 else "")
        return f"\n\n{E.WARN} These roles {text}: {names}"

    @commands .hybrid_group (name ="nightmode",aliases =[],help ="Manages Nightmode feature",invoke_without_command =True )
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,10 ,commands .BucketType .user )
    @commands .max_concurrency (1 ,per =commands .BucketType .guild ,wait =False )
    @commands .guild_only ()
    async def nightmode (self ,ctx ):
        view = ui.LayoutView()
        container = ui.Container(accent_color=None)

        container.add_item(ui.TextDisplay(f"# {ctx.guild.name} Nightmode Management"))
        container.add_item(ui.Separator())

        main_info = (
            "Nightmode swiftly disables dangerous permissions for roles, like stripping `ADMINISTRATION` rights, "
            "while preserving original settings for seamless restoration.\n\n"
            "**Make sure to keep my ROLE above all roles you want to protect.**\n\n"
            "**Available Commands:**\n"
            f"{E.BULLET} `{ctx.prefix}nightmode enable` - Enable nightmode\n"
            f"{E.BULLET} `{ctx.prefix}nightmode disable` - Disable nightmode"
        )

        if ctx.bot.user.avatar:
            container.add_item(ui.Section(ui.TextDisplay(main_info), accessory=ui.Thumbnail(ctx.bot.user.avatar.url)))
        else:
            container.add_item(ui.TextDisplay(main_info))

        container.add_item(ui.Separator())
        container.add_item(ui.TextDisplay(f"**Requested by:** {ctx.author.mention}"))
        view.add_item(container)
        await ctx .send (view=view)

    @nightmode .command (name ="enable",help ="Enable nightmode")
    @commands .has_permissions (administrator =True )
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,10 ,commands .BucketType .user )
    async def enable_nightmode (self ,ctx ):
        if ctx .guild .member_count <50 :
            view = ui.LayoutView()
            container = ui.Container(accent_color=None)
            container.add_item(ui.TextDisplay(f"# {E.ERROR} Access Denied"))
            container.add_item(ui.Separator())
            container.add_item(ui.TextDisplay('Your Server Doesn\'t Meet My 50 Member Criteria'))
            view.add_item(container)
            return await ctx .send (view=view)

        own =ctx .author .id ==ctx .guild .owner_id
        check =await self .is_extra_owner (ctx .author ,ctx .guild )
        if not own and not check :
            view = ui.LayoutView()
            container = ui.Container(accent_color=None)
            container.add_item(ui.TextDisplay(f"# {E.ERROR} Access Denied"))
            container.add_item(ui.Separator())
            container.add_item(ui.TextDisplay('Only Server Owner Or Extraowner Can Run This Command!'))
            view.add_item(container)
            return await ctx .send (view=view)

        if not own and not (
        ctx .guild .me .top_role .position <=ctx .author .top_role .position
        ):
            view = ui.LayoutView()
            container = ui.Container(accent_color=None)
            container.add_item(ui.TextDisplay(f"# {E.WARN} Access Denied"))
            container.add_item(ui.Separator())
            container.add_item(ui.TextDisplay('Only Server Owner or Extraowner Having **Higher role than me can run this command**'))
            view.add_item(container)
            return await ctx .send (view=view)

        db_conn = await self.db.ensure_connection()
        async with db_conn.execute('SELECT roleId FROM Nightmode WHERE guildId = ?',(str (ctx .guild .id ),))as cursor :
            stored =[row [0 ]for row in await cursor .fetchall ()]
        active =False
        for role_id in stored :
            role =ctx .guild .get_role (int (role_id ))
            if role is None or role .permissions .administrator :
                # Deleted, or restored by hand: nothing left to restore.
                await self .forget_role (db_conn ,ctx .guild .id ,role_id )
            elif role .position <ctx .guild .me .top_role .position :
                active =True
        if active :
            view = ui.LayoutView()
            container = ui.Container(accent_color=None)
            container.add_item(ui.TextDisplay("# Already Enabled"))
            container.add_item(ui.Separator())
            container.add_item(ui.TextDisplay('Nightmode is already enabled.'))
            view.add_item(container)
            return await ctx .send (view=view)

        bot_highest_role =ctx .guild .me .top_role
        manageable_roles =[
        role for role in ctx .guild .roles
        if role .position <bot_highest_role .position
        and role .name !='@everyone'
        and role .permissions .administrator
        and not role .managed
        ]

        if not manageable_roles :
            view = ui.LayoutView()
            container = ui.Container(accent_color=None)
            container.add_item(ui.TextDisplay("# No Admin Roles Found"))
            container.add_item(ui.Separator())
            container.add_item(ui.TextDisplay('No Roles Found With Admin Permissions'))
            view.add_item(container)
            return await ctx .send (view=view)

        admin_permissions =discord .Permissions (administrator =True )
        changed_roles =[]
        failed_roles =[]
        for role in manageable_roles :
            # Saved before the edit, so a restart half way through can't lose track of a role.
            await db_conn.execute ('''
            INSERT OR REPLACE INTO Nightmode (guildId, roleId, adminPermissions)
            VALUES (?, ?, ?)
            ''',(str (ctx .guild .id ),str (role .id ),int (admin_permissions .value )))
            await db_conn.commit ()
            permissions =role .permissions
            permissions .administrator =False
            try :
                await role .edit (permissions =permissions ,reason ='Nightmode ENABLED')
                changed_roles .append (role )
            except discord .HTTPException :
                await self .forget_role (db_conn ,ctx .guild .id ,role .id )
                failed_roles .append (role )
        manageable_roles =changed_roles

        if not manageable_roles :
            view = ui.LayoutView()
            container = ui.Container(accent_color=None)
            container.add_item(ui.TextDisplay(f"# {E.ERROR} Nightmode Not Enabled"))
            container.add_item(ui.Separator())
            container.add_item(ui.TextDisplay("I couldn't change any admin role. I need the **Manage Roles** permission and a role above them."))
            view.add_item(container)
            return await ctx .send (view=view)

        view = ui.LayoutView()
        container = ui.Container(accent_color=None)
        container.add_item(ui.TextDisplay(f"# {E.VERIFIED} Success"))
        container.add_item(ui.Separator())

        success_info = (
            f"Nightmode enabled! Dangerous Permissions Disabled For **{len(manageable_roles)}** Manageable Roles.\n\n"
            "**Protected Roles:**\n" +
            "\n".join([f"{E.ENABLED} {role.mention}" for role in manageable_roles[:5]]) +
            (f"\n...and {len(manageable_roles) - 5} more" if len(manageable_roles) > 5 else "") +
            self .failed_note (failed_roles ,"still have Administrator")
        )

        container.add_item(ui.TextDisplay(success_info))
        container.add_item(ui.Separator())
        container.add_item(ui.TextDisplay(f"**Executor:** {ctx.author.mention}"))
        view.add_item(container)
        await ctx .send (view=view)

    @nightmode .command (name ="disable",help ="Disable nightmode")
    @commands .has_permissions (administrator =True )
    @blacklist_check ()
    @ignore_check ()
    @commands .cooldown (1 ,10 ,commands .BucketType .user )
    async def disable_nightmode (self ,ctx ):
        own =ctx .author .id ==ctx .guild .owner_id
        check =await self .is_extra_owner (ctx .author ,ctx .guild )
        if not own and not check :
            view = ui.LayoutView()
            container = ui.Container(accent_color=None)
            container.add_item(ui.TextDisplay(f"# {E.WARN} Access Denied"))
            container.add_item(ui.Separator())
            container.add_item(ui.TextDisplay('Only Server Owner Or Extraowner Can Run This Command!'))
            view.add_item(container)
            return await ctx .send (view=view)

        if not own and not (
        ctx .guild .me .top_role .position <=ctx .author .top_role .position
        ):
            view = ui.LayoutView()
            container = ui.Container(accent_color=None)
            container.add_item(ui.TextDisplay(f"# {E.WARN} Access Denied"))
            container.add_item(ui.Separator())
            container.add_item(ui.TextDisplay('Only Server Owner or Extraowner Having **Higher role than me can run this command**'))
            view.add_item(container)
            return await ctx .send (view=view)

        db_conn = await self.db.ensure_connection()
        async with db_conn.execute ('SELECT roleId, adminPermissions FROM Nightmode WHERE guildId = ?',(str (ctx .guild .id ),))as cursor :
            stored_roles =await cursor .fetchall ()

        if not stored_roles :
            view = ui.LayoutView()
            container = ui.Container(accent_color=None)
            container.add_item(ui.TextDisplay("# Not Enabled"))
            container.add_item(ui.Separator())
            container.add_item(ui.TextDisplay('Nightmode is not enabled.'))
            view.add_item(container)
            return await ctx .send (view=view)

        restored_roles = []
        failed_roles = []
        for role_id ,admin_permissions in stored_roles :
            role =ctx .guild .get_role (int (role_id ))
            if role :
                permissions =role .permissions
                if admin_permissions :
                    permissions .administrator =True
                try :
                    await role .edit (permissions =permissions ,reason ='Nightmode DISABLED')
                except discord .HTTPException :
                    # Kept in the table, so running disable again retries just these.
                    failed_roles .append (role )
                    continue
                restored_roles.append(role)
            await self .forget_role (db_conn ,ctx .guild .id ,role_id )

        view = ui.LayoutView()
        container = ui.Container(accent_color=None)
        container.add_item(ui.TextDisplay(f"# {E.WARN} Partly Restored" if failed_roles else f"# {E.VERIFIED} Success"))
        container.add_item(ui.Separator())

        success_info = (
            f"Nightmode disabled! Restored Permissions For **{len(restored_roles)}** Manageable Roles.\n\n"
            "**Restored Roles:**\n" +
            "\n".join([f"{E.ENABLED} {role.mention}" for role in restored_roles[:5]]) +
            (f"\n...and {len(restored_roles) - 5} more" if len(restored_roles) > 5 else "") +
            self .failed_note (failed_roles ,"did not get Administrator back. Give me Administrator and a role above them, then run this command again")
        )

        container.add_item(ui.TextDisplay(success_info))
        container.add_item(ui.Separator())
        container.add_item(ui.TextDisplay(f"**Executor:** {ctx.author.mention}"))
        view.add_item(container)
        await ctx .send (view=view)
