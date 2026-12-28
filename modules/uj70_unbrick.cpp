#include "uj70_unbrick.h"

UJ70_Unbrick::UJ70_Unbrick(QWidget *parent)
    : QWidget(parent)
{
    connect(this, SIGNAL(get_filename_to_write()), parent, SLOT(get_filename_to_write()));
    connect(this, SIGNAL(set_filename_to_write(QString)), parent, SLOT(set_filename_to_write(QString)));
    connect(this, SIGNAL(send_logwindow_message(QString,bool,bool)), parent, SLOT(send_logwindow_message(QString,bool,bool)));
    connect(this, SIGNAL(set_progressbar_value(int)), parent, SLOT(set_progressbar_value(int)));
}

UJ70_Unbrick::~UJ70_Unbrick()
{

}

// The CH347 library is 64-bit, so a 64-bit Python 3 is needed
bool UJ70_Unbrick::find_python()
{
    const QList<QStringList> candidates = { {"python"}, {"py", "-3"}, {"python3"} };

    for (const QStringList &candidate : candidates)
    {
        QProcess process;
        QStringList args = candidate.mid(1);
        process.start(candidate.at(0), args + QStringList{"-c", "import sys, struct; print(sys.version_info[0], struct.calcsize('P'))"});
        if (!process.waitForStarted(5000) || !process.waitForFinished(15000))
            continue;
        if (process.exitCode() == 0 && process.readAllStandardOutput().trimmed() == "3 8")
        {
            python = candidate.at(0);
            python_args = args;
            return STATUS_SUCCESS;
        }
    }
    return STATUS_ERROR;
}

void UJ70_Unbrick::handle_script_line(QString line)
{
    static const QRegularExpression percent("(\\d+)%");

    // Command line hint of the script, this program asks with a message box instead
    if (line.contains("--go"))
        return;

    script_output.append(line + "\n");
    emit send_logwindow_message(line, true, true);
    qDebug() << line;

    QRegularExpressionMatch match = percent.match(line);
    if (match.hasMatch())
        emit set_progressbar_value(match.captured(1).toInt());
}

void UJ70_Unbrick::read_script_output(QProcess *process)
{
    script_buffer.append(process->readAll());
    while (script_buffer.contains('\n'))
    {
        int end = script_buffer.indexOf('\n');
        QString line = QString::fromUtf8(script_buffer.left(end)).trimmed();
        script_buffer.remove(0, end + 1);
        if (!line.isEmpty())
            handle_script_line(line);
    }
}

bool UJ70_Unbrick::run_script(QString script, QStringList args)
{
    QProcess process;
    QEventLoop loop;
    QProcessEnvironment environment = QProcessEnvironment::systemEnvironment();

    script_buffer.clear();
    script_output.clear();
    environment.insert("PYTHONUNBUFFERED", "1");
    process.setProcessEnvironment(environment);
    process.setProcessChannelMode(QProcess::MergedChannels);
    connect(&process, &QProcess::readyRead, this, [this, &process]() { read_script_output(&process); });
    connect(&process, QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished), &loop, &QEventLoop::quit);

    process.start(python, python_args + QStringList{script_dir + script} + args);
    if (!process.waitForStarted(5000))
    {
        emit send_logwindow_message("Unable to start Python!", true, true);
        return STATUS_ERROR;
    }
    if (process.state() != QProcess::NotRunning)
        loop.exec();

    script_buffer.append('\n');
    read_script_output(&process);
    emit set_progressbar_value(0);

    if (process.exitStatus() != QProcess::NormalExit || process.exitCode() != 0)
        return STATUS_ERROR;

    return STATUS_SUCCESS;
}

// Closing the program would stop the script in the middle of a flash block
bool UJ70_Unbrick::eventFilter(QObject *object, QEvent *event)
{
    if (event->type() == QEvent::Close)
    {
        event->ignore();
        emit send_logwindow_message("Please wait until the ECU is ready, the program can not be closed now.", true, true);
        return true;
    }
    return QWidget::eventFilter(object, event);
}

bool UJ70_Unbrick::unbrick_uj70()
{
    QDir dir("./");
    QString filename_flash = emit get_filename_to_write();
    QString filename_backup = "uj70_backup_" + QDateTime::currentDateTime().toString("yyyyMMdd_HHmmss") + ".bin";

    if (filename_flash.isEmpty())
    {
        filename_flash = QFileDialog::getOpenFileName(this, tr("Open ROM file"), "./", tr("Calibration file (*.bin *.hex)"));
        if (filename_flash.isEmpty())
        {
            QMessageBox::information(this, tr("ROM file"), "No ROM file selected!");
            return STATUS_ERROR;
        }
        filename_flash = "./" + dir.relativeFilePath(filename_flash);
        emit set_filename_to_write(filename_flash);
    }
    if (QFileInfo(filename_flash).size() != flash_size)
    {
        QMessageBox::warning(this, tr("ROM file"), "The ROM file must be a raw image of exactly 512 KB.");
        return STATUS_ERROR;
    }
    if (!QFile::exists(script_dir + "m32r_flash.py"))
    {
        QMessageBox::warning(this, tr("JTAG scripts"), "The folder " + script_dir + " is missing.");
        return STATUS_ERROR;
    }
    if (find_python())
    {
        QMessageBox::warning(this, tr("Python"), "64-bit Python 3 is needed for JTAG and was not found.");
        return STATUS_ERROR;
    }

    if (QMessageBox::question(this, tr("JTAG"), "Connect the CH347 adapter to header N002 and switch +12v on.\n\n"
                              "The whole flash is read to a backup file first. Nothing is written before you confirm it.\n\nContinue?") != QMessageBox::Yes)
        return STATUS_ERROR;

    emit send_logwindow_message("Reading flash over JTAG to " + filename_backup + ", please wait...", true, true);
    if (run_script("m32r_jtag.py", {"read", filename_backup}))
    {
        emit send_logwindow_message("Reading failed, nothing was written to ECU!", true, true);
        return STATUS_ERROR;
    }

    emit send_logwindow_message("Comparing backup with " + filename_flash, true, true);
    if (run_script("m32r_flash.py", {"write", filename_flash, "--backup", filename_backup}))
    {
        emit send_logwindow_message("This file can not be written, nothing was written to ECU!", true, true);
        return STATUS_ERROR;
    }
    if (script_output.contains("blocks to write: none"))
    {
        QMessageBox::information(this, tr("Flash file"), "ECU already has this ROM, nothing to write.");
        return STATUS_SUCCESS;
    }
    if (QMessageBox::question(this, tr("Flash file"), script_output + "\nWriting one block takes 2 to 4 minutes. "
                              "Do not switch +12v off and do not unplug the adapter.\n\nWrite these blocks now?") != QMessageBox::Yes)
    {
        emit send_logwindow_message("Cancelled, nothing was written to ECU.", true, true);
        return STATUS_ERROR;
    }

    window()->installEventFilter(this);
    bool status = run_script("m32r_flash.py", {"write", filename_flash, "--backup", filename_backup, "--go"});
    window()->removeEventFilter(this);

    if (status)
    {
        emit send_logwindow_message("Flash failed! Keep +12v on and try again. Backup of the original flash: " + filename_backup, true, true);
        return STATUS_ERROR;
    }
    emit send_logwindow_message("Done! Switch +12v off, unplug the JTAG adapter, switch +12v on and use ECU Init.", true, true);

    return STATUS_SUCCESS;
}
